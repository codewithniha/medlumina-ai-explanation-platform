"""
Module 3 -- Automated Report Generation Module
FE-3: Identify and describe key radiological findings including
location, size, and characteristics of abnormalities.

Combines, per positive finding:
    - WHICH finding             (abnormality_detector.py / Module 2)
    - WHERE it is                (anatomy.py, from the finding's own region)
    - HOW BIG it is               (size.py, from the same region)
    - WHAT it looks like           (characteristics.py, from Module 2's
                                     confidence score)
into one `CharacterizedFinding`, plus a ready-to-use sentence for
structured_report.py's FINDINGS section.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import config3  # noqa: F401  (import first -- puts Module 2 on sys.path)
from .abnormality_detector import DetectedAbnormality
from .anatomy import describe_location, get_content_bbox
from . import characteristics
from . import size as size_mod  # avoid shadowing this module's own `size` locals


def _display(disease: str) -> str:
    """'pleural_effusion' -> 'Pleural Effusion'."""
    return disease.replace("_", " ").title()


def _spans_both_sides(regions: List[dict], content_bbox: Tuple[float, float, float, float]) -> bool:
    """True if this finding's regions include at least one whose centroid
    falls in the left third of the content box AND at least one in the
    right third -- i.e. actual multi-region evidence on both sides, not
    just one off-center region (which stays reported as that single side,
    not upgraded to "bilateral" on its own)."""
    if len(regions) < 2:
        return False
    x0, y0, x1, y1 = content_bbox
    width = max(x1 - x0, 1.0)
    rel_xs = [min(max((r["center_xy"][0] - x0) / width, 0.0), 1.0) for r in regions]
    return any(x < 1 / 3 for x in rel_xs) and any(x > 2 / 3 for x in rel_xs)


@dataclass
class CharacterizedFinding:
    disease: str
    display_name: str
    positive_prob: float
    method: str
    region_count: int
    ctr: Optional[float]
    location: str
    size_description: Optional[dict]   # size.describe_size() output, or None if no region
    characteristic: dict               # characteristics.describe_characteristic() output
    sentence: str                      # ready-to-use FINDINGS-section sentence
    content_bbox_estimated: bool       # True if anatomy.get_content_bbox() had to fall back


def characterize(
    detections: Dict[str, DetectedAbnormality],
    image_path: str,
    padded_size: int,
    prob_threshold: float,
) -> List[CharacterizedFinding]:
    """
    :param detections: `AbnormalityDetector.detect()` output.
    :param image_path: same path passed to `detect()` -- needed again
        here to re-derive the content box (see anatomy.get_content_bbox());
        not stored on `DetectedAbnormality` since it's a per-image, not
        per-disease, quantity.
    :param padded_size: `AbnormalityDetector.last_padded_size` from the
        matching `detect()` call.
    :param prob_threshold: a disease qualifies for the FINDINGS section
        only if `positive_prob` exceeds this -- the same semantics as
        Module 2/5's own `prob_threshold` (this is a DIFFERENT, coarser
        gate than `predicted_positive`, which uses each disease's own
        calibrated/probe threshold; a caller who wants exactly Module 2's
        `predicted_positive` diseases can pass `prob_threshold=0.0` and
        filter on `.predicted_positive` on the input `detections` first).
    :return: characterized findings for qualifying diseases, ranked
        highest-confidence first -- the order structured_report.py renders
        the FINDINGS section in.
    """
    content = get_content_bbox(image_path, padded_size)
    content_bbox = content["bbox"]

    # Shared rule: with the trust layer active, a finding qualifies only if it is `present`
    # (validated AND above its operating point). `prob_threshold` is the legacy fallback.
    qualifying = [d for d in detections.values()
                  if (d.predicted_positive if d.status else d.positive_prob > prob_threshold)]
    qualifying.sort(key=lambda d: d.positive_prob, reverse=True)

    out: List[CharacterizedFinding] = []
    for d in qualifying:
        bilateral = _spans_both_sides(d.regions, content_bbox)
        primary_region = d.regions[0] if d.regions else None

        location = describe_location(d.disease, primary_region, content_bbox, bilateral=bilateral)
        size_desc = size_mod.describe_size(primary_region, content_bbox) if primary_region else None
        char = characteristics.describe_characteristic(d.disease, d.positive_prob)

        multiplicity = f", {len(d.regions)} sites" if len(d.regions) > 1 else ""
        if size_desc is not None:
            sentence = (
                f"{char['phrase']} in {location}, involving {size_desc['description']}"
                f"{multiplicity} (confidence {d.positive_prob * 100:.1f}%, {d.method})."
            )
        else:
            sentence = (
                f"{char['phrase']} in {location} (confidence {d.positive_prob * 100:.1f}%, {d.method})."
            )
        if d.ctr is not None:
            sentence = sentence[:-1] + f"; measured cardiothoracic ratio {d.ctr:.2f}."

        out.append(CharacterizedFinding(
            disease=d.disease,
            display_name=_display(d.disease),
            positive_prob=d.positive_prob,
            method=d.method,
            region_count=len(d.regions),
            ctr=d.ctr,
            location=location,
            size_description=size_desc,
            characteristic=char,
            sentence=sentence,
            content_bbox_estimated=content["estimated"],
        ))
    return out