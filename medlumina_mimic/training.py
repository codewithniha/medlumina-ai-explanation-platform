"""Batched features, masked training, and compact checkpoint round-trips."""

import hashlib
import logging
import math
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import average_precision_score
from torch.nn import functional as F
from torch.utils.data import TensorDataset

from .data import DISEASES, loader
from .model import BLOCKS, DIM, IMAGE_FILE, REVISION, precision


WORKSPACE = Path("/home/coder/project")
MAX_CHECKPOINT = 384 * 2**20
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrainSettings:
    batch_size: int = 8
    accumulation: int = 4
    backbone_lr: float = 1e-6
    head_lr: float = 1e-4
    epochs: int = 15
    patience: int = 4
    warmup_fraction: float = 0.05
    weight_decay: float = 0.01
    clip_norm: float = 1.0
    anchor_weight: float = 0.10
    loss: str = "bce"
    fused: bool = False
    seed: int = 42

    def __post_init__(self):
        if min(self.batch_size, self.accumulation, self.epochs, self.patience) < 1:
            raise ValueError("Batch size, accumulation, epochs, and patience must be positive")
        if not 0 <= self.warmup_fraction < 1 or min(self.backbone_lr, self.head_lr, self.clip_norm) <= 0:
            raise ValueError("Invalid optimizer or scheduler settings")
        if self.loss not in {"bce", "focal", "asymmetric"}:
            raise ValueError(f"Unknown loss: {self.loss}")


@dataclass
class Features:
    x: torch.Tensor
    y: torch.Tensor
    groups: torch.Tensor
    row: torch.Tensor
    unreadable: int

    def batches(self, settings, device):
        return loader(
            TensorDataset(self.x, self.y, self.groups, self.row),
            batch_size=settings.batch_size, workers=0, device=device,
            shuffle=True, image=False, seed=settings.seed,
        )


@torch.inference_mode()
def collect(model, batches):
    model.eval()
    columns = [[], [], [], []]
    failed = 0
    readable = 0
    for step, (batch, skipped) in enumerate(batches, start=1):
        failed += skipped
        if batch is not None:
            pixels, y, groups, row = batch
            with precision(model.device):
                features = model.embedding(pixels.to(model.device, non_blocking=True))
            readable += len(y)
            for output, values in zip(columns, (features.float().cpu(), y, groups, row)):
                output.append(values)
        if step % 1024 == 0 or step == len(batches):
            LOGGER.info("Embedding batches %d/%d | readable=%d | unreadable=%d",
                        step, len(batches), readable, failed)
    if not columns[0]:
        raise ValueError("The partition has no readable images")
    return Features(*(torch.cat(column) for column in columns), failed)


@torch.inference_mode()
def feature_logits(model, features, method, batch_size=1024):
    return torch.cat([
        model.logits(batch.to(model.device), method).float().cpu()
        for batch in features.x.split(batch_size)
    ]).numpy()


def masked_terms(logits, targets, pos_weight, loss="bce"):
    mask = (targets == 0) | (targets == 1)
    y = targets.masked_fill(~mask, 0)
    values = F.binary_cross_entropy_with_logits(logits.float(), y, reduction="none", pos_weight=pos_weight)
    if loss != "bce":
        probability = logits.float().sigmoid()
        error = torch.where(y.bool(), 1 - probability, probability)
        gamma = 2 if loss == "focal" else torch.where(y.bool(), 1, 4)
        values = values * error.pow(gamma)
    return values.masked_fill(~mask, 0).sum(), mask.sum()


def positive_weights(targets):
    pos = targets.eq(1).sum(0).float()
    neg = targets.eq(0).sum(0).float()
    weights = ((neg + 1) / (pos + 1)).clamp(0.5, 20.0)
    return torch.where((pos > 0) & (neg > 0), weights, 1.0)


def macro_ap(y, logits):
    scores = []
    for target, values in zip(y.T, logits.T):
        observed = np.isin(target, (0., 1.))
        if np.unique(target[observed]).size == 2:
            scores.append(average_precision_score(target[observed], values[observed]))
    if not scores:
        raise ValueError("Selection partition has no disease with both positive and negative labels")
    return float(np.mean(scores))


def workspace_path(path):
    path = Path(path).resolve()
    if not path.is_relative_to(WORKSPACE) or path == WORKSPACE:
        raise ValueError("Artifacts must remain inside the project workspace")
    return path


def sha256(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _tensor_bytes(value):
    if isinstance(value, torch.Tensor):
        return value.numel() * value.element_size()
    if isinstance(value, dict):
        return sum(map(_tensor_bytes, value.values()))
    if isinstance(value, (list, tuple)):
        return sum(map(_tensor_bytes, value))
    return 0


def save_compact(payload, path, max_bytes=MAX_CHECKPOINT):
    path = workspace_path(path)
    estimate = _tensor_bytes(payload) + 2**20
    if estimate > max_bytes or shutil.disk_usage(WORKSPACE).free < 2 * estimate:
        raise OSError("Checkpoint exceeds its size budget or available project space")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        torch.save(payload, temporary)
        if temporary.stat().st_size > max_bytes:
            raise OSError("Serialized checkpoint exceeds its size budget")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def delta(model, method, stage):
    keys = tuple(f"{block}." for block in BLOCKS[:stage])
    return {
        "version": 1, "revision": REVISION, "method": method, "stage": stage,
        "diseases": list(DISEASES), "dimension": DIM,
        "head": {name: value.detach().cpu().clone() for name, value in model.head.state_dict().items()},
        "backbone": {
            name: value.detach().cpu().clone()
            for name, value in model.image.named_parameters() if name.startswith(keys)
        },
    }


@torch.no_grad()
def apply_delta(model, checkpoint, method=None):
    stage = checkpoint["stage"]
    kind = checkpoint["method"]
    if (checkpoint["version"] != 1 or checkpoint["revision"] != REVISION
            or checkpoint["diseases"] != list(DISEASES) or checkpoint["dimension"] != DIM
            or kind not in {"linear_probe", "fine_tuned"} or kind != (method or kind)
            or stage not in range(len(BLOCKS) + 1)
            or (kind == "linear_probe" and stage != 0)):
        raise ValueError("Checkpoint architecture, task, or disease order does not match")
    parameters = dict(model.image.named_parameters())
    expected = {name for name in parameters if name.startswith(tuple(f"{b}." for b in BLOCKS[:stage]))}
    if set(checkpoint["backbone"]) != expected:
        raise ValueError("Checkpoint backbone tensors do not match the declared stage")
    # A prior candidate may have changed either block. Reset untouched
    # parameters from the one immutable public checkpoint.
    reset = {name for name in parameters if name.startswith(tuple(f"{b}." for b in BLOCKS))} - expected
    if reset:
        base = torch.load(model.directory / IMAGE_FILE, map_location="cpu", weights_only=True)
        for name in reset:
            parameters[name].copy_(base[name])
    for name, tensor in checkpoint["backbone"].items():
        if tensor.shape != parameters[name].shape:
            raise ValueError(f"Checkpoint tensor shape mismatch for {name}")
        parameters[name].copy_(tensor)
    model.head.load_state_dict(checkpoint["head"], strict=True)
    model.image.requires_grad_(False)
    model.eval()
    return kind


def load_classifier(model, path, method=None):
    checkpoint = torch.load(workspace_path(path), map_location="cpu", weights_only=True)
    return apply_delta(model, checkpoint, method)


def _optimizer(model, settings, tune):
    groups = [{"params": list(model.head.parameters()), "lr": settings.head_lr}]
    if tune:
        for index, block in enumerate(BLOCKS):
            groups.append({
                "params": list(model.image.get_submodule(block).parameters()),
                "lr": settings.backbone_lr / 2**index,
            })
    return torch.optim.AdamW(
        groups, weight_decay=settings.weight_decay,
        fused=settings.fused and model.device.type == "cuda",
    )


def _schedule(step, total, warm):
    if warm and step < warm:
        return (step + 1) / warm
    progress = min(1.0, (step - warm) / max(1, total - warm))
    return 0.5 * (1 + math.cos(math.pi * progress))


def fit(model, train, validation, targets, settings, *, tune=False, anchor=None,
        resume_file=None, resume=False, identity=None, stage_override=None, stop_after=None):
    method = "fine_tuned" if tune else "linear_probe"
    optimizer = _optimizer(model, settings, tune)
    total = max(1, math.ceil(len(train) / settings.accumulation) * settings.epochs)
    warm = min(total - 1, round(total * settings.warmup_fraction))
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda step: _schedule(step, total, warm))
    pos_weight = positive_weights(targets).to(model.device)
    start, best, best_score, stale, history = 0, None, -math.inf, 0, []
    resume_key = {"settings": asdict(settings), "method": method, "cohort": identity}
    if resume and resume_file is not None and Path(resume_file).is_file():
        state = torch.load(workspace_path(resume_file), map_location="cpu", weights_only=True)
        if state["key"] != resume_key:
            raise ValueError("Resume settings or the data cohort changed")
        apply_delta(model, state["current"], method)
        optimizer.load_state_dict(state["optimizer"])
        scheduler.load_state_dict(state["scheduler"])
        train.generator.set_state(state["sampler"])
        torch.random.set_rng_state(state["rng"])
        if model.device.type == "cuda":
            torch.cuda.set_rng_state(state["cuda_rng"], model.device)
        start, best, best_score, stale, history = (
            state["epoch"] + 1, state["best"], state["score"], state["stale"], state["history"]
        )

    end = min(settings.epochs, start + stop_after) if stop_after is not None else settings.epochs
    for epoch in range(start, end):
        if stale >= settings.patience:
            break
        stage = min(2, (epoch + 1) // 2) if tune else 0
        if stage_override is not None:
            stage = stage_override
        model.set_stage(stage)
        optimizer.zero_grad(set_to_none=True)
        denominator, step_count, skipped = 0, 0, 0
        epoch_total, epoch_weight = 0.0, 0
        for step, item in enumerate(train, 1):
            if tune:
                batch, dropped = item
                skipped += dropped
            else:
                batch = item
            if batch is not None:
                x, y, _, rows = batch
                x = x.to(model.device, non_blocking=True)
                y = y.to(model.device, non_blocking=True)
                with precision(model.device):
                    embedding = model.embedding(x) if tune else x
                logits = model.logits(embedding, method)
                loss, count = masked_terms(logits, y, pos_weight, settings.loss)
                weight = int(count)
                if weight:
                    if tune and anchor is not None and stage > 0 and settings.anchor_weight:
                        reference = anchor[rows].to(model.device, non_blocking=True)
                        valid = reference.isfinite().all(-1)
                        similarity = F.cosine_similarity(embedding, reference.nan_to_num())
                        alignment = ((1 - similarity) * valid).sum() / valid.sum().clamp_min(1)
                        loss = loss + weight * settings.anchor_weight * alignment
                    loss.backward()
                    denominator += weight
                    epoch_total += float(loss.detach())
                    epoch_weight += weight
            if step % settings.accumulation == 0 or step == len(train):
                if denominator:
                    params = [p for group in optimizer.param_groups for p in group["params"] if p.grad is not None]
                    for parameter in params:
                        parameter.grad.div_(denominator)
                    torch.nn.utils.clip_grad_norm_(params, settings.clip_norm, error_if_nonfinite=True)
                    optimizer.step()
                    scheduler.step()
                    step_count += 1
                    denominator = 0
                optimizer.zero_grad(set_to_none=True)
            if step % 1024 == 0 or step == len(train):
                LOGGER.info("%s epoch %d/%d | batch %d/%d | optimizer steps=%d",
                            method, epoch + 1, settings.epochs, step, len(train), step_count)
        if not step_count:
            raise ValueError("No usable labeled minibatches were available for training")
        features = collect(model, validation) if tune else validation
        scores = feature_logits(model, features, method)
        score = macro_ap(features.y.numpy(), scores)
        if score > best_score:
            best, best_score, stale = delta(model, method, stage), score, 0
        else:
            stale += 1
        history.append({
            "epoch": epoch + 1, "selection_macro_ap": score, "optimizer_steps": step_count,
            "train_loss": epoch_total / epoch_weight, "stage": stage, "unreadable": skipped,
        })
        LOGGER.info("%s epoch %d | selection macro AP=%.5f | stage=%d | patience=%d/%d",
                    method, epoch + 1, score, stage, stale, settings.patience)
        if resume_file is not None:
            save_compact({
                "key": resume_key, "epoch": epoch, "current": delta(model, method, stage),
                "optimizer": optimizer.state_dict(), "scheduler": scheduler.state_dict(),
                "best": best, "score": best_score, "stale": stale, "history": history,
                "sampler": train.generator.get_state(), "rng": torch.random.get_rng_state(),
                "cuda_rng": torch.cuda.get_rng_state(model.device) if model.device.type == "cuda" else None,
            }, resume_file)
    if best is None:
        raise ValueError("No checkpoint was selected")
    apply_delta(model, best, method)
    return best, best_score, history
