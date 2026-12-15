"""
Module 5 -- Disease Prediction and Visual Explanation Module
FE-1: Identify specific regions on X-ray images corresponding to
diagnosed conditions mentioned in reports or queries.

INPUT: a raw phrase-grounding heatmap from Module 2
(BioViLTAligner.localization_map()) -- a (H, W) array of cosine
similarities between every image patch and a disease's text embedding,
possibly with NaN at the crop margins.

This file does NOT recompute anything Module 2 already owns (the
heatmap itself, the disease probability). It only:
  1. Normalizes the heatmap the SAME way Module 2's own visualize.py
     does (per-image min-max, NaN-aware) -- reused directly from
     visualize.normalize_heatmap() so Module 2 and Module 5 threshold
     the identical numbers, rather than two subtly different
     normalizations drifting apart over time.
  2. Thresholds the normalized map at REGION_THRESHOLD.
  3. Finds connected components (scikit-image) above that cutoff.
  4. Returns one dict per region: bounding box, center, a circle radius
     sized to that region, and its peak activation -- everything
     annotate.py needs to draw a circle and point an arrow at it.

This is a HEATMAP-DERIVED locator ("the model's attention for this
finding concentrated here"), not a trained pixel-accurate segmentation.
Circles are the right honesty level for a phrase-grounding signal:
precise enough to point a viewer somewhere real, without implying a
level of localization accuracy this method was never trained to
guarantee.
"""

from typing import List

import numpy as np
from skimage import measure

from .visualize import normalize_heatmap  # Module 2's own normalization -- single source of truth

from .config5 import REGION_THRESHOLD, MIN_REGION_FRACTION, MAX_RADIUS_FRACTION


def find_biomarker_regions(
    heatmap: np.ndarray,
    threshold: float = REGION_THRESHOLD,
    min_region_frac: float = MIN_REGION_FRACTION,
    max_radius_frac: float = MAX_RADIUS_FRACTION,
) -> List[dict]:
    """
    :param heatmap: (H, W) raw similarity map from
        BioViLTAligner.localization_map(). May contain NaN at the
        out-of-crop margins -- NaN pixels can never form a region.
    :param threshold: cutoff on the PER-IMAGE-NORMALIZED [0, 1] heatmap
        -- NOT the whole-image disease probability from Module 2's
        classify()/_score_disease(), which is a different number
        (global-embedding cosine margin vs. per-patch grid values).
        Module 2's probability decides WHICH diseases get visualized
        at all; this threshold decides WHERE within that disease's
        heatmap a circle gets drawn.
    :param min_region_frac: drop connected regions smaller than this
        fraction of the image area -- suppresses single-pixel noise
        left over from the Gaussian-smoothed similarity map.
    :param max_radius_frac: cap a region's circle radius at this
        fraction of min(H, W). A broad, low-contrast activation can
        clear `threshold` over a large fraction of the lung field --
        without this cap its circle would balloon out to cover half
        the chest. The circle is centered on the region's true
        centroid either way; this only stops it from growing past a
        legible "pointer" size when the underlying blob is huge.
    :return: regions sorted largest-first (by TRUE area, before any
        radius cap -- so "largest" still reflects the real activation
        size), each a dict with bbox_xyxy, center_xy, radius_px,
        peak_activation, area_px. Empty list means the heatmap never
        crossed `threshold` anywhere for this disease -- callers
        should surface that explicitly (a labeled-but-uncircled
        finding) rather than silently drawing nothing.
    """
    normalized = normalize_heatmap(heatmap)
    valid = ~np.isnan(normalized)
    mask = valid & (normalized >= threshold)
    if not mask.any():
        return []

    h, w = heatmap.shape
    max_radius = max_radius_frac * min(h, w)

    min_pixels = max(1, int(min_region_frac * mask.size))
    labeled = measure.label(mask, connectivity=2)
    regions = []
    for prop in measure.regionprops(labeled):
        if prop.area < min_pixels:
            continue
        minr, minc, maxr, maxc = prop.bbox
        cy, cx = prop.centroid
        # Circle radius from the region's larger bounding-box dimension,
        # padded 15% so the circle comfortably contains an irregular
        # (non-circular) activation blob rather than just its tight box
        # -- then capped so one broad blob can't swallow the image.
        radius = max(maxr - minr, maxc - minc) / 2.0 * 1.15
        radius = min(radius, max_radius)
        region_vals = normalized[labeled == prop.label]
        regions.append({
            "bbox_xyxy": (int(minc), int(minr), int(maxc), int(maxr)),
            "center_xy": (int(round(cx)), int(round(cy))),
            "radius_px": int(round(radius)),
            "peak_activation": round(float(np.nanmax(region_vals)), 3),
            "area_px": int(prop.area),
        })
    regions.sort(key=lambda r: r["area_px"], reverse=True)
    return regions