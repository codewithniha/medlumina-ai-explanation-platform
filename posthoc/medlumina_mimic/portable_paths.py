"""Package-local paths and integrity checks for the original selected model."""
import hashlib
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def configured(name, default):
    path = Path(os.getenv(name) or default).expanduser()
    return (PROJECT_ROOT / path).resolve()


WORKSPACE = configured("MEDLUMINA_WORKSPACE", PROJECT_ROOT)
MIMIC_ROOT = configured("MEDLUMINA_MIMIC_ROOT", "data/mimic-cxr-jpg")
RUN = WORKSPACE / "medlumina_runs"
BASE_CACHE = configured("MEDLUMINA_MODEL_CACHE", ".model_cache")
CHECKPOINT = configured("MEDLUMINA_CHECKPOINT", RUN / "fine_tuned.pt")
EXPECTED_CHECKPOINT = "bab206f5ccc79b30b005970ba1970c14ace5b1d4aae5dffc69ca351f32d4d976"

PRETRAINED = {
    "biovil_t_image_model_proj_size_128.pt": "b2399d73dc2a68b9f3a1950e864ae0ecd24093fb07aa459d7e65807ebdc0fb77",
    "config.json": "e18c4d0656ad72395dd6f5e3827aa8b5c7bd9c9045318d10c3d130a84aadab8b",
    "pytorch_model.bin": "6d86a8d760eaa09c9a55d57cc6f6bb01b0cbccb8b827fc775a79f37a8fbda76c",
    "special_tokens_map.json": "303df45a03609e4ead04bc3dc1536d0ab19b5358db685b6f3da123d05ec200e3",
    "tokenizer_config.json": "971d7e13339bf707b96ed1b2196371a84bf66f6cafcc9ac55feadd44d3031fd9",
    "vocab.txt": "e025f479c3a7ce6e248971bfe1b409708db0439e9488d30e254f81f27f75d678",
}


def verify_pretrained(directory):
    directory = directory.expanduser().resolve()
    for name, expected in PRETRAINED.items():
        with (directory / name).open("rb") as file:
            actual = hashlib.file_digest(file, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"BioViL-T checksum mismatch: {name}")
    return directory
