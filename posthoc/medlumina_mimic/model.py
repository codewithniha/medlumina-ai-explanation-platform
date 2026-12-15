"""BioViL-T inference, supervised logits, and classifier-specific attribution."""

import hashlib
import os
from contextlib import nullcontext
from pathlib import Path

import torch
from huggingface_hub import hf_hub_download
from torch import nn
from torch.nn import functional as F
from torch.utils.checkpoint import checkpoint

from .data import DISEASES, decode, preprocessing
from .preprocessing import letterbox
from .prompts import get_prompts


REVISION = "301f526e823b805d3fe712d0cf06a66f042789c5"
REPO = "microsoft/BiomedVLP-BioViL-T"
IMAGE_FILE = "biovil_t_image_model_proj_size_128.pt"
IMAGE_MD5 = "a83080e2f23aa584a4f2b24c39b1bb64"
from .portable_paths import BASE_CACHE as CACHE
DIM = 128
BLOCKS = ("encoder.encoder.layer4", "encoder.encoder.layer3")


def runtime():
    requested = os.getenv("MEDLUMINA_DEVICE", "auto").lower()
    if requested not in {"auto", "cpu", "cuda"}:
        raise ValueError("MEDLUMINA_DEVICE must be auto, cpu or cuda")
    if requested == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested, but this PyTorch installation cannot see a CUDA GPU.")
    device = torch.device(("cuda" if torch.cuda.is_available() else "cpu") if requested == "auto" else requested)
    if device.type == "cuda":
        torch.backends.fp32_precision = "tf32"
        torch.backends.cuda.matmul.fp32_precision = "tf32"
        torch.backends.cudnn.fp32_precision = "tf32"
    return device


def precision(device):
    if device.type == "cuda" and torch.cuda.is_bf16_supported(including_emulation=False):
        return torch.autocast("cuda", dtype=torch.bfloat16)
    return nullcontext()


def snapshot(cache=CACHE):
    direct = os.getenv("MEDLUMINA_BIOVIL_DIR")
    if direct:
        from .portable_paths import verify_pretrained
        return verify_pretrained(Path(direct))
    try:
        path = hf_hub_download(
            REPO, IMAGE_FILE, revision=REVISION, cache_dir=cache,
            local_files_only=True, token=False,
        )
    except OSError as error:
        raise RuntimeError(
            "The approved public BioViL-T revision must be present in the local model cache."
        ) from error
    from .portable_paths import verify_pretrained
    return verify_pretrained(Path(path).parent)


def image_model(directory):
    from health_multimodal.image.model.model import ImageModel
    from health_multimodal.image.model.types import ImageEncoderType

    path = directory / IMAGE_FILE
    with path.open("rb") as handle:
        checksum = hashlib.file_digest(handle, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
    if checksum != IMAGE_MD5:
        raise ValueError("BioViL-T image weights do not match the upstream checksum")
    model = ImageModel(img_encoder_type=ImageEncoderType.RESNET50_MULTI_IMAGE, joint_feature_size=DIM)
    state = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True)
    return model.eval().requires_grad_(False)


def text_engine(directory):
    from health_multimodal.text.inference_engine import TextInferenceEngine
    from health_multimodal.text.model import CXRBertModel, CXRBertTokenizer

    tokenizer = CXRBertTokenizer.from_pretrained(str(directory), local_files_only=True)
    model, loading = CXRBertModel.from_pretrained(
        str(directory), local_files_only=True, output_loading_info=True,
    )
    unused = {"bert.pooler.dense.weight", "bert.pooler.dense.bias"}
    if (loading["missing_keys"] or loading["mismatched_keys"] or loading["error_msgs"]
            or set(loading["unexpected_keys"]) - unused):
        raise ValueError("BioViL-T text weights do not match the expected projection model")
    return TextInferenceEngine(tokenizer=tokenizer, text_model=model.eval().requires_grad_(False))


@torch.inference_mode()
def prompt_vectors(directory, device, chunk=64):
    # Encode the fixed registry once and release the text model. CPU is
    # sufficient and leaves GPU memory for the image model.
    engine = text_engine(directory)
    prompts, groups, unique, positions = [], [], [], {}
    for disease in DISEASES:
        entries = get_prompts(disease)
        for polarity in ("positive", "negative"):
            start = len(prompts)
            prompts.extend(entries[polarity])
            groups.append(slice(start, len(prompts)))
    for prompt in prompts:
        if prompt not in positions:
            positions[prompt] = len(unique)
            unique.append(prompt)
    embeddings = torch.cat([
        engine.get_embeddings_from_prompt(unique[i:i + chunk], normalize=True, verbose=False).float()
        for i in range(0, len(unique), chunk)
    ])
    centers = torch.stack([
        embeddings[[positions[prompt] for prompt in prompts[group]]].mean(dim=0)
        for group in groups
    ])
    vectors = F.normalize(centers, dim=-1).reshape(len(DISEASES), 2, DIM)
    if not torch.isfinite(vectors).all():
        raise ValueError("Non-finite text embeddings")
    # Inference tensors must be cloned outside inference mode before they
    # can participate in autograd elsewhere.
    return vectors.to(device)


class Classifier(nn.Module):
    def __init__(self, directory, device):
        super().__init__()
        self.directory = directory
        self.image = image_model(directory).to(device)
        self.head = nn.Linear(DIM, len(DISEASES)).to(device)
        self.device = device
        self.transform = preprocessing()
        self.activation_checkpointing = False
        self.compiled_embedding = None
        self.prompts = None

    def load_prompts(self):
        if self.prompts is None:
            self.prompts = prompt_vectors(self.directory, self.device).clone()
        return self.prompts

    def set_stage(self, stage):
        self.image.eval().requires_grad_(False)
        self.head.train()
        for block in BLOCKS[:stage]:
            self.image.get_submodule(block).requires_grad_(True)

    def enable_compile(self, sample):
        """Check eager/compiled agreement before opting into compilation."""
        compiled = torch.compile(self._embedding, dynamic=False)
        with torch.no_grad(), precision(self.device):
            torch.testing.assert_close(compiled(sample), self._embedding(sample), atol=3e-3, rtol=3e-2)
        self.set_stage(1)
        parameter = next(self.image.get_submodule(BLOCKS[0]).parameters())
        try:
            with precision(self.device):
                eager = self._embedding(sample)
                actual = compiled(sample)
            upstream = torch.linspace(0, 1, DIM, device=self.device)
            gradients = [torch.autograd.grad((embedding * upstream).sum(), parameter)[0]
                         for embedding in (eager, actual)]
            torch.testing.assert_close(gradients[0], gradients[1], atol=4e-3, rtol=5e-2)
        finally:
            self.set_stage(0)
        self.compiled_embedding = compiled

    def _unnormalized(self, pixels):
        return self.image(pixels).projected_global_embedding

    def _embedding(self, pixels):
        if self.activation_checkpointing and torch.is_grad_enabled():
            values = checkpoint(self._unnormalized, pixels, use_reentrant=False)
        else:
            values = self._unnormalized(pixels)
        return F.normalize(values.float(), dim=-1)

    def embedding(self, pixels):
        run = self.compiled_embedding or self._embedding
        return run(pixels)

    def logits(self, embedding, method):
        if method == "zero_shot":
            prompts = self.load_prompts()
            return embedding @ (prompts[:, 0] - prompts[:, 1]).T
        if method in {"linear_probe", "fine_tuned"}:
            return self.head(embedding)
        raise ValueError(f"Unrecognized classifier: {method}")

    @torch.inference_mode()
    def visual(self, image):
        gray = decode(image)
        padded = letterbox(gray, fill=0)
        pixels = self.transform.transform(padded)[None].to(self.device)
        with precision(self.device):
            features = self.image(pixels)
        return {
            "padded_image": padded,
            "pixels": pixels,
            "patches": features.projected_patch_embeddings[0].float(),
            "global": F.normalize(features.projected_global_embedding.float(), dim=-1),
        }

    @torch.inference_mode()
    def contribution(self, visual, disease, method):
        index = DISEASES.index(disease)
        if method == "zero_shot":
            prompts = self.load_prompts()
            weights = prompts[index, 0] - prompts[index, 1]
        else:
            weights = self.head.weight[index]
        patches = visual["patches"]
        scale = patches.mean(dim=(1, 2)).norm().clamp_min(1e-12)
        # The mean contribution equals the active raw logit minus head bias.
        return (torch.einsum("c,chw->hw", weights.float(), patches) / scale).cpu()

    def map_to_image(self, grid, padded):
        from health_multimodal.vlp.inference_engine import ImageTextInferenceEngine

        return ImageTextInferenceEngine.convert_similarity_to_image_size(
            grid.cpu(), width=padded.width, height=padded.height, resize_size=512,
            crop_size=448, val_img_transform=self.transform.transform, interpolation="bilinear",
        )


class PretrainedGrounding:
    """Optional standalone phrase-grounding component kept on CPU."""

    def __init__(self, classifier):
        self.classifier = classifier
        self.original = image_model(classifier.directory)

    @torch.inference_mode()
    def map(self, visual, disease, polarity):
        from health_multimodal.vlp.inference_engine import ImageTextInferenceEngine

        if polarity not in {"positive", "negative"}:
            raise ValueError("polarity must be positive or negative")
        pixels = visual["pixels"].cpu()
        patches = F.normalize(self.original(pixels).projected_patch_embeddings[0].float(), dim=0)
        prompt = self.classifier.load_prompts()[DISEASES.index(disease), int(polarity == "negative")].cpu()
        grid = ImageTextInferenceEngine._get_similarity_map_from_embeddings(
            patches.permute(1, 2, 0).contiguous(), prompt[None],
        )
        return self.classifier.map_to_image(grid, visual["padded_image"])
