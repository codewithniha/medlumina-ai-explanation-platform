"""
Module 3 -- Automated Report Generation Module
FE-3 (location component): turn one of Module 2's biomarker regions
(`biomarker_localization.find_biomarker_regions()` output -- a bbox and
centroid in pixel coordinates on the letterbox-PADDED SQUARE image the
model actually saw) into a plain-English anatomical zone description,
e.g. "right upper zone" or "left costophrenic angle".

WHY THIS IS COORDINATE-DRIVEN, NOT DISEASE-DRIVEN
--------------------------------------------------------------------------
It would be easy -- and wrong -- to hard-code "cardiomegaly is always
central" or "pneumothorax is always apical" and skip looking at the
region at all. That would silently describe what a textbook says instead
of what THIS image's heatmap actually activated on, which is exactly the
kind of unearned precision the rest of this codebase goes out of its way
to avoid (see biomarker_localization.py's own docstring: "the right
honesty level for a phrase-grounding signal"). Every location description
this file produces is derived from the region's actual centroid; the
disease is used ONLY to pick the anatomically-correct NOUN for the
structure involved (e.g. "cardiac silhouette" for cardiomegaly vs.
"pleural space" for a pneumothorax), never to override where the model's
attention concentrated.

WHY THE ZONE GRID IS FIT TO THE ORIGINAL IMAGE, NOT THE PADDED SQUARE
--------------------------------------------------------------------------
`preprocessing.letterbox()` pads the ORIGINAL image to a square by adding
flat black bars on whichever axis is shorter, centered. A naive "top third
of the padded square" grid would silently include padding for any X-ray
that isn't already square, biasing zone calls toward "central" for
wide films and toward the edges for tall ones. Since Module 3 has the
original `image_path` anyway, `get_content_bbox()` below re-derives
exactly the region letterbox() padded around (same centered-square-pad
arithmetic, run in reverse) directly from the file, and every zone
boundary is computed relative to THAT box, not the padded canvas.

This only works for formats a plain `PIL.Image.open()` can size correctly
-- true for the PNG input the project's own scope document specifies for
Module 1 (see Scope section, FE-1: "Accept X-ray images ... in ... (PNG)").
For a DICOM/NIfTI input (formats Module 2's own loader supports but which
Module 1 does not currently accept), `PIL.Image.open()` may fail or
disagree with the pixel array `health_multimodal.load_image()` actually
used; `get_content_bbox()` falls back to treating the full padded square
as the content region in that case (the same behavior every disease's
zone description had before this refinement) rather than raising, and the
returned dict says so via `"estimated": False`.

DOCUMENTED ASSUMPTION -- LATERALITY
--------------------------------------------------------------------------
Standard PA/AP chest radiograph convention (and the convention CheXpert,
MIMIC-CXR and the IU Chest X-ray dataset -- this project's three named
data sources -- all store their images in) places the patient's
anatomical RIGHT side on the LEFT side of the image. A plain PNG carries
no orientation metadata to confirm this, so it is an assumption stated
here explicitly, not a detected fact -- a laterally flipped or mirrored
input would invert every "left"/"right" call below. This is the same
class of caveat as Module 2's own "Note on trust": stated once, clearly,
rather than quietly assumed and never mentioned. See this package's
README, "Limitations", for the corresponding scope entry (LI-5).
"""

from typing import Optional, Tuple

from PIL import Image, UnidentifiedImageError

# ---------------------------------------------------------------------------
# Per-disease anatomical noun -- WHAT structure a location sentence should
# say the finding is in, independent of WHERE the region actually sits.
# Kept in one place (rather than inlined in structured_report.py) so a new
# disease added to Module 2's prompts.DISEASE_FINDINGS has one obvious
# place to also register here; get_structure_noun() falls back to a
# generic phrase for anything not listed rather than raising, so a missing
# entry degrades gracefully instead of breaking report generation.
STRUCTURE_NOUN = {
    "enlarged_cardiomediastinum": "mediastinal contour",
    "cardiomegaly": "cardiac silhouette",
    "lung_opacity": "lung field",
    "lung_lesion": "lung parenchyma",
    "edema": "perihilar and interstitial lung markings",
    "consolidation": "lung field",
    "pneumonia": "lung field",
    "atelectasis": "lung volume",
    "pneumothorax": "pleural space",
    "pleural_effusion": "costophrenic angle / pleural space",
    "pleural_other": "pleural surface",
    "fracture": "osseous structures of the thoracic cage",
    "support_devices": "chest, along the projected device course",
}
_DEFAULT_STRUCTURE_NOUN = "imaged field"


def get_structure_noun(disease: str) -> str:
    """Anatomically-appropriate noun phrase for `disease`, for use in a
    location sentence -- e.g. "in the {noun}". Never raises: an
    unregistered disease key gets a generic fallback so a newly added
    Module 2 disease doesn't break report generation before anyone gets
    around to registering it here."""
    return STRUCTURE_NOUN.get(disease, _DEFAULT_STRUCTURE_NOUN)


def get_content_bbox(image_path: str, padded_size: int) -> dict:
    """
    Re-derive the bounding box, in padded-square pixel coordinates, that
    `preprocessing.letterbox()` pasted the ORIGINAL (pre-pad) image into.

    :param image_path: the same path passed to
        `BioViLTAligner.encode_image()`.
    :param padded_size: the padded square's side length in pixels (i.e.
        `visual["padded_image"].size[0]` -- width == height, since
        letterbox() always produces a square).
    :return: {"bbox": (x0, y0, x1, y1), "estimated": bool}. `estimated`
        is False only when the original file's own dimensions were read
        successfully and letterbox()'s centered-pad arithmetic could be
        replayed exactly; True means "couldn't read the original size,
        treating the whole padded square as content" -- callers should
        widen their zone tolerance (or just note the uncertainty) in that
        case rather than trust "left"/"right" as tightly as normal.
    """
    try:
        if isinstance(image_path, Image.Image):
            orig_w, orig_h = image_path.size
        else:
            with Image.open(image_path) as im:
                orig_w, orig_h = im.size
    except (UnidentifiedImageError, OSError, ValueError):
        return {"bbox": (0, 0, padded_size, padded_size), "estimated": True}

    side = max(orig_w, orig_h)
    if side <= 0:
        return {"bbox": (0, 0, padded_size, padded_size), "estimated": True}

    # letterbox() padded the original up to `side`, not necessarily
    # `padded_size` -- if health_multimodal's own loader (used at actual
    # inference time) decoded the file to different pixel dimensions than
    # a plain PIL open did (can happen for some DICOM/NIfTI paths, though
    # not for the PNG input this project's scope specifies), rescale.
    scale = padded_size / float(side)
    w, h = orig_w * scale, orig_h * scale
    x0 = (padded_size - w) / 2.0
    y0 = (padded_size - h) / 2.0
    return {"bbox": (x0, y0, x0 + w, y0 + h), "estimated": False}


def _lateral_zone(rel_x: float) -> str:
    """rel_x in [0, 1] across the CONTENT box's width. Thirds, per the
    documented PA/AP laterality convention (image-left = patient-right)."""
    if rel_x < 1 / 3:
        return "right"      # image-left third = patient's right
    if rel_x > 2 / 3:
        return "left"       # image-right third = patient's left
    return "central"


def _vertical_zone(rel_y: float) -> str:
    """rel_y in [0, 1] across the CONTENT box's height. Standard
    radiology "zone" terminology for describing a level within the chest."""
    if rel_y < 1 / 3:
        return "upper zone"
    if rel_y > 2 / 3:
        return "lower zone"
    return "mid zone"


def describe_location(
    disease: str,
    region: Optional[dict],
    content_bbox: Tuple[float, float, float, float],
    bilateral: bool = False,
) -> str:
    """
    :param disease: registered Module 2 disease key -- used only to pick
        the structure noun (see get_structure_noun()), never the position.
    :param region: one entry from `find_biomarker_regions()` (has
        "center_xy"), or None if no region cleared REGION_THRESHOLD.
    :param content_bbox: (x0, y0, x1, y1) from `get_content_bbox()`.
    :param bilateral: True if the caller has already determined (by
        comparing multiple regions -- see findings_characterizer.py) that
        this finding's regions span both lateral zones. Overrides the
        single region's own laterality call with "bilateral" while still
        using its vertical zone, since "bilateral upper zone" is
        meaningful but a single region can't itself decide bilaterality.
    :return: a natural-language location phrase, e.g. "the right lower
        zone of the lung field" or, if `region` is None, a phrase naming
        only the structure ("the cardiac silhouette") since no position
        was strongly localized.
    """
    structure = get_structure_noun(disease)
    if region is None:
        return f"the {structure} (no discrete region localized above threshold)"

    x0, y0, x1, y1 = content_bbox
    width, height = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    cx, cy = region["center_xy"]
    rel_x = min(max((cx - x0) / width, 0.0), 1.0)
    rel_y = min(max((cy - y0) / height, 0.0), 1.0)

    lateral = "bilateral" if bilateral else _lateral_zone(rel_x)
    vertical = _vertical_zone(rel_y)

    if lateral == "central":
        return f"the {vertical} of the {structure}"
    if lateral == "bilateral":
        return f"the {vertical}s, bilaterally, of the {structure}"
    return f"the {lateral} {vertical} of the {structure}"
