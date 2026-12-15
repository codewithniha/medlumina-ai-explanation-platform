"""Grouped calibration, confidence intervals and in-memory deletion tests."""

import json
import os
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedGroupKFold
from torch.nn import functional as F

from .data import DISEASES, decode
from .model import precision
from .training import workspace_path


def _rates(y, guess):
    tp = np.sum((y == 1) & guess)
    tn = np.sum((y == 0) & ~guess)
    fp = np.sum((y == 0) & guess)
    fn = np.sum((y == 1) & ~guess)
    sens = float(tp / (tp + fn)) if tp + fn else None
    spec = float(tn / (tn + fp)) if tn + fp else None
    f1 = float(2 * tp / (2 * tp + fp + fn)) if 2 * tp + fp + fn else None
    balanced = (sens + spec) / 2 if sens is not None and spec is not None else None
    return {"f1": f1, "sensitivity": sens, "specificity": spec, "balanced_accuracy": balanced}


def _metrics(y, probability, covered, threshold, bins=10):
    coverage = float(covered.mean()) if covered.size else None
    observed = np.isin(y, (0, 1))
    if not observed.any():
        return dict.fromkeys(("auroc", "auprc", "brier", "ece", "f1", "sensitivity", "specificity",
                              "balanced_accuracy", "covered_labeled"), None) | {"coverage": coverage}
    y, p, kept = y[observed], probability[observed], covered[observed]
    both = np.unique(y).size == 2
    indices = np.minimum((p * bins).astype(int), bins - 1)
    ece = sum(float(at.mean()) * abs(float(p[at].mean()) - float(y[at].mean()))
              for k in range(bins) if (at := indices == k).any())
    return {
        "auroc": float(roc_auc_score(y, p)) if both else None,
        "auprc": float(average_precision_score(y, p)) if both else None,
        **_rates(y, p >= threshold),
        "brier": float(np.mean((p - y) ** 2)),
        "ece": ece,
        "coverage": coverage,
        "covered_labeled": float(kept.mean()),
    }


def _bootstrap_indices(groups, n, seed):
    unique, inverse = np.unique(groups, return_inverse=True)
    order = np.argsort(inverse, kind="stable")
    ends = np.cumsum(np.bincount(inverse))
    rows = np.split(order, ends[:-1])
    rng = np.random.default_rng(seed)
    for _ in range(n):
        yield np.concatenate([rows[j] for j in rng.integers(len(unique), size=len(unique))])


def _auc_lower(y, logits, groups, n, seed):
    scores = [
        roc_auc_score(y[rows], logits[rows])
        for rows in _bootstrap_indices(groups, n, seed)
        if np.unique(y[rows]).size == 2
    ]
    return float(np.quantile(scores, .025)) if len(scores) >= max(20, n // 2) else None


def _fit_logistic(logits, y):
    # Scaling is fit on this fold only. Convert back to a logit slope
    # and intercept so inference needs no pickle or sklearn estimator.
    center, scale = float(logits.mean()), max(float(logits.std()), 1e-6)
    classifier = LogisticRegression().fit(((logits - center) / scale)[:, None], y)
    slope = float(classifier.coef_[0, 0]) / scale
    intercept = float(classifier.intercept_[0]) - slope * center
    return slope, intercept


@dataclass
class Calibration:
    classifier_id: str
    records: dict

    def score(self, disease, logits):
        record = self.records[disease]
        probability = expit(record["slope"] * np.asarray(logits) + record["intercept"])
        if record["validated"]:
            status = np.where(probability >= record["present"], "present",
                              np.where(probability >= record["possible"], "possible", "not_detected"))
        else:
            status = np.full(probability.shape, "not_assessed")
        return probability, status

    def save(self, destination):
        write_json({"classifier_id": self.classifier_id, "records": self.records}, destination)

    @classmethod
    def load(cls, path, classifier_id):
        result = cls(**json.loads(workspace_path(path).read_text()))
        if result.classifier_id != classifier_id or set(result.records) != set(DISEASES):
            raise ValueError("Calibration does not belong to this classifier and disease registry")
        return result


def fit_calibration(logits, targets, groups, classifier_id, *,
                    min_class_patients=20, min_lower_auc=0.60, specificity=0.90, seed=42):
    records = {}
    for i, disease in enumerate(DISEASES):
        observed = np.isin(targets[:, i], (0, 1))
        y, x, g = targets[observed, i], logits[observed, i], groups[observed]
        if not np.isfinite(x).all():
            raise ValueError("Calibration logits must be finite")
        support = [len(np.unique(g[y == c])) for c in (0, 1)]
        rec = {
            "validated": False, "slope": 1.0, "intercept": 0.0,
            "present": 0.5, "possible": 0.5, "lower_auroc": None,
            "negative_patients": support[0], "positive_patients": support[1],
            "reason": "insufficient_patient_support",
        }
        records[disease] = rec
        if min(support) < max(2, min_class_patients):
            continue
        folds = min(5, min(support), len(np.unique(g)))
        oof = np.full(len(y), np.nan)
        for train, hold in StratifiedGroupKFold(folds, shuffle=True, random_state=seed).split(x, y, g):
            if set(g[train]).intersection(g[hold]):
                raise AssertionError("Calibration fold has overlapping patients")
            if np.unique(y[train]).size != 2:
                break
            slope, intercept = _fit_logistic(x[train], y[train])
            if slope <= 0:
                break
            oof[hold] = expit(slope * x[hold] + intercept)
        if not np.isfinite(oof).all():
            rec["reason"] = "grouped_calibration_unstable"
            continue
        slope, intercept = _fit_logistic(x, y)
        if slope <= 0:
            rec["reason"] = "nonpositive_calibration_slope"
            continue
        lower = _auc_lower(y, oof, g, 120, seed + i)
        fpr, tpr, thresholds = roc_curve(y, oof, drop_intermediate=False)
        thresholds = np.minimum(thresholds, np.nextafter(1.0, 2.0))
        eligible = np.flatnonzero(fpr <= 1.0 - specificity + 1e-12)
        high = eligible[np.argmax(tpr[eligible])]
        balanced = np.argmax(tpr - fpr)
        valid = lower is not None and lower >= min_lower_auc
        rec.update(slope=slope, intercept=intercept, present=float(thresholds[high]),
                   possible=float(min(thresholds[high], thresholds[balanced])),
                   lower_auroc=lower, validated=valid,
                   reason="validated" if valid else "low_grouped_auc")
    return Calibration(classifier_id, records)


def evaluate(logits, y, groups, calibration=None, *, bootstrap=200, seed=42):
    probabilities = expit(logits)
    coverage = np.ones(y.shape, dtype=bool)
    thresholds = np.full(len(DISEASES), 0.5)
    if calibration is not None:
        for i, disease in enumerate(DISEASES):
            probabilities[:, i], status = calibration.score(disease, logits[:, i])
            coverage[:, i] = np.isin(status, ("present", "not_detected"))
            thresholds[i] = calibration.records[disease]["present"]
    results = []
    for i, disease in enumerate(DISEASES):
        observed = np.isin(y[:, i], (0, 1))
        row = {
            "disease": disease, "images": len(y), "patients": int(np.unique(groups).size),
            "positives": int((y[:, i] == 1).sum()), "negatives": int((y[:, i] == 0).sum()),
            "threshold": float(thresholds[i]),
            "supported": bool(calibration is None or calibration.records[disease]["validated"]),
        }
        actual = _metrics(y[:, i], probabilities[:, i], coverage[:, i], thresholds[i])
        if calibration is not None and not row["supported"]:
            # Keep ranking and probability diagnostics for unsupported diseases.
            for key in ("f1", "sensitivity", "specificity", "balanced_accuracy"):
                actual[key] = None
        row.update(actual)
        values = defaultdict(list)
        for rows in _bootstrap_indices(groups, bootstrap, seed + i):
            stats = _metrics(y[rows, i], probabilities[rows, i], coverage[rows, i], thresholds[i])
            for key, value in stats.items():
                if actual[key] is not None and value is not None:
                    values[key].append(value)
        row["patient_bootstrap_95ci"] = {
            key: [float(v) for v in np.quantile(values[key], [0.025, 0.975])]
            if len(values[key]) >= max(20, bootstrap // 2) else None
            for key in actual
        }
        selected = coverage[:, i] & observed
        row["selective"] = _rates(y[selected, i], probabilities[selected, i] >= thresholds[i])
        results.append(row)
    return results


@torch.inference_mode()
def deletion_pair(model, visual, disease, method, generator, fraction=0.15, random_repeats=3):
    """Compare deletion of high-contribution pixels with equal-area random deletion."""
    pixels = visual["pixels"]
    grid = model.contribution(visual, disease, method).to(model.device)
    height, width = pixels.shape[-2:]
    upsampled = F.interpolate(grid[None, None], size=(height, width), mode="bilinear", align_corners=False)
    total = height * width
    n = max(1, int(total * fraction))
    top = upsampled.flatten().topk(n).indices
    random_indices = [torch.randperm(total, generator=generator)[:n].to(model.device)
                      for _ in range(random_repeats)]
    variants = pixels.repeat(2 + random_repeats, 1, 1, 1).flatten(2)
    fill = variants[0].mean(dim=-1, keepdim=True)
    for j, index in enumerate([top, *random_indices], start=1):
        variants[j, :, index] = fill
    with precision(model.device):
        features = model.embedding(variants.reshape(-1, pixels.shape[1], height, width))
    scores = model.logits(features, method)[:, DISEASES.index(disease)]
    return float(scores[0] - scores[1]), float(scores[0] - scores[2:].mean())


def faithfulness(model, frame, method, *, limit=30, seed=42):
    results = defaultdict(list)
    random = torch.Generator().manual_seed(seed)
    used = 0
    for row in frame.sample(frac=1, random_state=seed).itertuples(index=False):
        diseases = [d for d in DISEASES if getattr(row, d) == 1]
        if not diseases:
            continue
        try:
            image = decode(row.path)
        except PermissionError:
            raise
        except OSError:
            continue
        visual = model.visual(image)
        # Rotate through eligible findings to avoid always taking column one.
        disease = diseases[used % len(diseases)]
        results[disease].append(deletion_pair(model, visual, disease, method, random))
        used += 1
        if used >= limit:
            break
    return {
        disease: {"cases": len(values), "targeted_logit_drop": float(np.mean(values, axis=0)[0]),
                  "random_logit_drop": float(np.mean(values, axis=0)[1]),
                  "target_minus_random": float(np.mean(np.subtract(*np.asarray(values).T)))}
        for disease, values in results.items()
    }


def write_json(payload, path):
    path = workspace_path(path)
    encoded = json.dumps(payload, indent=2, allow_nan=False)
    if len(encoded.encode()) > 2**20:
        raise ValueError("Aggregate JSON exceeds the artifact size budget")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(encoded)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
