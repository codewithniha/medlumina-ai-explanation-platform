"""
Module 2 -- Vision-Language Alignment Module
Biomarker localization: turns a phrase-grounding heatmap (from
BioViLTAligner.localization_map()) into discrete, circled regions on the
X-ray, instead of a full-image color wash.

WHY CIRCLES, NOT THE FULL-IMAGE OVERLAY
--------------------------------------------------------------------------
visualize.py's save_dual_overlay() tints the ENTIRE image by similarity --
useful as a raw-signal sanity check, but not what the corrected
requirement asks for: "encircle the disease area... and show probability
of <disease>." This module instead:

  1. Normalizes the heatmap exactly the way visualize.py does (per-image
     min-max, NaN-aware -- see visualize.normalize_heatmap(), reused here
     rather than duplicated, so both files threshold the SAME numbers).
  2. Thresholds the normalized map at a fixed cutoff (default 0.50).
  3. Finds the resulting connected regions with scikit-image (already a
     transitive dependency of hi-ml-multimodal -- see its own
     requirements_run.txt -- pinned directly in this project's
     requirements.txt too since it's now imported directly, not just
     transitively).
  4. Draws one circle per region, sized to that region's bounding box,
     with a color-coded legend line per disease showing its probability.

This is a HEATMAP-DERIVED locator ("the model's attention for this
finding concentrated here"), not a trained pixel-accurate segmentation --
ctr.py's U-Net is this module's one genuinely trained segmentation, and
it stays cardiomegaly-only for the reason explained there. Circles are
the right honesty level for a phrase-grounding signal: precise enough to
point a viewer somewhere real, not so precise that it implies a level of
localization accuracy this method was never trained to guarantee.
"""

from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage import measure

from .visualize import normalize_heatmap

# Fixed, high-contrast palette so several diseases stay visually
# distinguishable on one image. Cycles (modulo) if more diseases than colors.
_PALETTE: List[Tuple[int, int, int]] = [
    (255, 0, 0), (0, 200, 255), (255, 200, 0), (0, 255, 100),
    (255, 0, 200), (150, 100, 255), (255, 140, 0), (60, 255, 60),
]


def find_biomarker_regions(
    heatmap: np.ndarray,
    threshold: float = 0.50,
    min_region_frac: float = 0.0015,
) -> List[dict]:
    """
    :param heatmap: (H, W) raw similarity map from
        BioViLTAligner.localization_map() -- may contain NaN at the
        out-of-crop margins (see visualize.py's module docstring: the
        448-crop out of a 512-resize never sees ~23% of pixels at the
        default config). NaN pixels can never form a region.
    :param threshold: cutoff on the PER-IMAGE-NORMALIZED [0, 1] heatmap --
        NOT the whole-image disease probability from
        BioViLTAligner.classify()/Module2Pipeline._score_disease(), which
        is a different number computed a different way (global-embedding
        cosine margin vs. per-patch grid values). inference.py's
        generate() uses BOTH: the disease-level probability decides WHICH
        diseases get visualized at all, this threshold decides WHERE
        within that disease's heatmap a circle gets drawn.
    :param min_region_frac: drop connected regions smaller than this
        fraction of the image area -- suppresses single-pixel noise left
        over from the Gaussian-smoothed similarity map.
    :return: regions sorted largest-first, each a dict with
        bbox_xyxy, center_xy, radius_px, peak_activation, area_px.
        Empty list means the heatmap never crossed `threshold` anywhere
        for this disease -- inference.py surfaces that explicitly rather
        than silently drawing nothing.
    """
    normalized = normalize_heatmap(heatmap)
    valid = ~np.isnan(normalized)
    mask = valid & (normalized >= threshold)
    if not mask.any():
        return []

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
        # (non-circular) activation blob rather than just its tight box.
        radius = max(maxr - minr, maxc - minc) / 2.0 * 1.15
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


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)   # Pillow >=10.1
    except TypeError:
        return ImageFont.load_default()             # older Pillow: fixed small bitmap font


def draw_encircled_biomarkers(
    image: Image.Image,
    disease_regions: Dict[str, dict],
    max_regions_per_disease: int = 3,
    circle_width: int = 3,
) -> Image.Image:
    """
    :param image: the padded SQUARE image the model actually saw
        (BioViLTAligner.encode_image()['padded_image']) -- same
        "what you see is what the model saw" convention visualize.py uses.
    :param disease_regions: {disease: {"probability": float,
        "regions": [<find_biomarker_regions() output>]}}. A disease with
        an empty "regions" list still gets its legend line (so a viewer
        can see it was reported even though the heatmap never
        concentrated anywhere strongly enough to circle) -- it's labeled,
        just with no circle drawn.
    """
    canvas = image.convert("RGB").copy()
    draw = ImageDraw.Draw(canvas)
    font = _font(max(14, canvas.width // 40))

    label_y = 6
    for i, (disease, info) in enumerate(disease_regions.items()):
        color = _PALETTE[i % len(_PALETTE)]
        pct = info["probability"] * 100
        label = f"{disease.replace('_', ' ').title()} ({pct:.1f}%)"
        regions = info.get("regions", [])[:max_regions_per_disease]
        if not regions:
            label += "  [no localized region above threshold]"

        for r in regions:
            cx, cy = r["center_xy"]
            radius = max(r["radius_px"], 12)  # floor so a tiny/noisy region still shows
            draw.ellipse(
                [cx - radius, cy - radius, cx + radius, cy + radius],
                outline=color, width=circle_width,
            )

        # One legend line per disease, top-left, color-matched to its
        # circles -- readable even when several diseases' circles overlap.
        text_bbox = draw.textbbox((8, label_y), label, font=font)
        draw.rectangle(
            [text_bbox[0] - 3, text_bbox[1] - 2, text_bbox[2] + 3, text_bbox[3] + 2],
            fill=(0, 0, 0),
        )
        draw.text((8, label_y), label, fill=color, font=font)
        label_y = text_bbox[3] + 6

    return canvas
