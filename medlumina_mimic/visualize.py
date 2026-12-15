import numpy as np


def _normalize_ignoring_nan(heatmap: np.ndarray) -> np.ndarray:
    """Per-image min-max normalization to [0, 1], over the non-NaN region
    only. NaN pixels are passed through as NaN (handled separately by the
    caller, which treats them as "outside the model's field of view")."""
    valid = ~np.isnan(heatmap)
    if not valid.any():
        return np.zeros_like(heatmap)
    lo, hi = heatmap[valid].min(), heatmap[valid].max()
    out = np.full_like(heatmap, np.nan)
    out[valid] = (heatmap[valid] - lo) / (hi - lo + 1e-8)
    return out


def normalize_heatmap(heatmap: np.ndarray) -> np.ndarray:
    """Public entry point for _normalize_ignoring_nan() -- the per-image,
    NaN-aware min-max normalization used both by this file's overlays and
    by biomarker_localization.py's region thresholding, so both stay on
    IDENTICAL normalized values for the same raw heatmap."""
    return _normalize_ignoring_nan(heatmap)
