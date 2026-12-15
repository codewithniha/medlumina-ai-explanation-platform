"""
Module 3 -- Automated Report Generation Module
FE-3 (size component): express one of Module 2's biomarker regions'
`area_px` as a descriptive size term.

WHAT THIS IS AND, JUST AS IMPORTANTLY, WHAT IT ISN'T
--------------------------------------------------------------------------
This is a HEURISTIC, RELATIVE size description -- "this activation covers
about 4% of the estimated lung field" bucketed into small / moderate /
large -- not a measured clinical dimension. A real radiologist reports a
nodule as "8mm" because the imaging geometry and pixel spacing are known;
nothing in this pipeline calibrates pixel-to-millimeter scale (a plain PNG
carries no such metadata, and BioViL-T's heatmap is a similarity map, not
a ruler). Reporting a fake millimeter figure would be exactly the kind of
unearned precision Module 2's own README explicitly avoids ("Where
something genuinely can't be verified ... it's called out rather than
asserted"). Every size string this file returns says "estimated" and
gives the percentage basis, so a reader can judge the claim rather than
mistake it for a measurement.

DENOMINATOR: the ESTIMATED LUNG FIELD, NOT THE WHOLE PADDED CANVAS
--------------------------------------------------------------------------
A region's `area_px` divided by the FULL padded-square canvas area would
understate every finding's size on a non-square film (more of the
denominator is letterbox padding, not anatomy) and isn't comparable
across images with different amounts of padding. Dividing by the
CONTENT box's area instead (see anatomy.get_content_bbox()) -- the actual
X-ray pixels, not the black bars around them -- gives a percentage that
means roughly the same thing regardless of the original film's aspect
ratio. It's still not "percent of lung field" in the strict clinical
sense (the content box includes soft tissue, ribs, mediastinum, not just
aerated lung), which is why the wording below says "of the imaged field",
not "of the lung field".
"""

from typing import Tuple

from .config3 import SIZE_BUCKETS


def bucket_label(fraction: float) -> str:
    """fraction: area_px / content_box_area, in [0, 1] (not clamped --
    a region can legitimately exceed 1.0 relative to a mis-estimated
    content box; SIZE_BUCKETS' last bucket is unbounded so this never
    raises). Returns the matching SIZE_BUCKETS label."""
    for cutoff, label in SIZE_BUCKETS:
        if fraction <= cutoff:
            return label
    return SIZE_BUCKETS[-1][1]  # unreachable given the inf-bounded last entry; kept for safety


def describe_size(region: dict, content_bbox: Tuple[float, float, float, float]) -> dict:
    """
    :param region: one entry from `find_biomarker_regions()` (has
        "area_px").
    :param content_bbox: (x0, y0, x1, y1) from `anatomy.get_content_bbox()`.
    :return: {"fraction": float, "percent": float, "bucket": str,
        "description": str}. `description` is the ready-to-use phrase,
        e.g. "an estimated 4.2% of the imaged field (moderate)".
    """
    x0, y0, x1, y1 = content_bbox
    content_area = max((x1 - x0) * (y1 - y0), 1.0)
    fraction = region["area_px"] / content_area
    percent = round(fraction * 100, 1)
    bucket = bucket_label(fraction)
    return {
        "fraction": round(fraction, 4),
        "percent": percent,
        "bucket": bucket,
        "description": f"an estimated {percent:.1f}% of the imaged field ({bucket})",
    }