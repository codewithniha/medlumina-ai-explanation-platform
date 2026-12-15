"""
Module 2 -- Vision-Language Alignment Module
Disease prompt bank
FIX for Tier-1 item #1 (expand + ensemble prompt templates)
EXTENDED to all 13 CheXpert pathology labels (was cardiomegaly-only)

WHY PROMPTS INSTEAD OF A TRAINED CLASSIFIER HEAD?
---------------------------------------------------
BioViL-T was never trained with a "cardiomegaly vs. normal" (or any other
disease) output layer. What it WAS trained to do, over paired (X-ray,
radiology report) data, is pull a matching image and sentence close
together in a shared 128-d embedding space and push a non-matching pair
apart. So Module 2 asks the model a question it already knows how to
answer, once per condition:

    "In embedding space, does this X-ray sit closer to a sentence
     describing <condition>, or a sentence describing its absence?"

CXR-BERT (BioViL-T's text tower) was itself pretrained on radiology-report
language specifically, which is part of why short, formulaic clinical
phrasing like the templates below works well here -- it's closer to what
the text encoder actually saw during pretraining than general prose is.

WHY TEMPLATE ENSEMBLING (Tier 1 #1)
---------------------------------------------------
Zero-shot CLIP-style models are known to be sensitive to exact prompt
wording -- Radford et al. (2021) found that prompt ensembling was worth
several points of accuracy on ImageNet with zero extra training, purely
from averaging over more phrasings of the same idea. Instead of trusting
one hand-typed sentence per class, we cross a small set of clinical
"finding" phrases with a larger set of sentence templates, generating far
more phrasings automatically, then average all of their embeddings. More
phrasings -> the averaged embedding sits closer to the "true" direction
for that condition in embedding space and is less sensitive to any single
sentence being oddly worded.

WHY THESE 13 CONDITIONS, SPECIFICALLY
---------------------------------------------------
This is CheXpert's 14-observation label set (Irvin et al., 2019) minus
"No Finding" -- the standard, most widely benchmarked multi-label taxonomy
for chest X-rays, and the one your own labeled data almost certainly
already uses if it comes from CheXpert, or can be mapped to if it comes
from somewhere else (see data_utils.py's CHEXPERT_COLUMNS for the exact
CheXpert CSV column names these keys correspond to). "No Finding" isn't
given its own prompt pair here -- it's the logical complement of "none of
the 13 below fired," computed downstream in inference.py rather than
asked of the model directly, since a model trained to describe SPECIFIC
findings has no natural "and here's a sentence that means literally
anything could be wrong" prompt to write symmetrically against "normal."
"Support Devices" is included for completeness (CheXpert tracks it), but
it's a device/finding, not a pathology -- worth knowing about, not
worth panicking over.

Each condition has POSITIVE findings (present) and NEGATIVE findings
(absent / normal); every finding is expanded through every template.
"""

from typing import List

TEMPLATES = [
    "{}",
    "a chest x-ray showing {}",
    "a chest radiograph showing {}",
    "this chest x-ray demonstrates {}",
    "this chest radiograph shows {}",
    "radiographic findings of {}",
    "an x-ray image consistent with {}",
    "the frontal chest radiograph shows {}",
    "findings on this x-ray: {}",
    "a radiology report describing {}",
    "clinical impression: {}",
    "pa chest film showing {}",
]

# ---------------------------------------------------------------------------
# CheXpert's 14 observations, minus "No Finding" (see docstring above).
# Dict key = the canonical disease name used everywhere else in Module 2
# (config.ACTIVE_DISEASE, --disease CLI args, calibration.json keys,
# checkpoint bookkeeping). data_utils.CHEXPERT_COLUMNS maps these to
# CheXpert's actual CSV column names.
# ---------------------------------------------------------------------------
DISEASE_FINDINGS = {
    "enlarged_cardiomediastinum": {
        "positive": [
            "an enlarged cardiomediastinal silhouette",
            "mediastinal widening",
            "widening of the mediastinum",
            "an enlarged mediastinal contour",
        ],
        "negative": [
            "a normal cardiomediastinal silhouette",
            "no mediastinal widening",
            "a mediastinum within normal limits",
            "a normal mediastinal contour",
        ],
    },
    "cardiomegaly": {
        "positive": [
            "cardiomegaly",
            "an enlarged cardiac silhouette",
            "cardiac enlargement",
            "an enlarged heart",
            "a cardiothoracic ratio greater than 0.5",
            "increased heart size",
        ],
        "negative": [
            "a normal cardiac silhouette",
            "a normal heart size",
            "no cardiomegaly",
            "a heart size within normal limits",
            "a normal cardiothoracic ratio",
            "no cardiac enlargement",
        ],
    },
    "lung_opacity": {
        "positive": [
            "a lung opacity",
            "an area of increased opacity in the lung",
            "airspace opacity",
            "a hazy opacity in the lung field",
        ],
        "negative": [
            "no lung opacity",
            "clear lung fields",
            "no airspace opacity",
            "lungs are clear",
        ],
    },
    "lung_lesion": {
        "positive": [
            "a pulmonary lesion",
            "a lung nodule or mass",
            "a focal lung lesion",
            "a suspicious pulmonary nodule",
        ],
        "negative": [
            "no pulmonary lesion",
            "no lung nodule or mass",
            "no focal lung lesion",
            "no suspicious pulmonary nodule",
        ],
    },
    "edema": {
        "positive": [
            "pulmonary edema",
            "vascular congestion consistent with edema",
            "interstitial edema",
            "signs of fluid overload in the lungs",
        ],
        "negative": [
            "no pulmonary edema",
            "no vascular congestion",
            "no interstitial edema",
            "no signs of fluid overload",
        ],
    },
    "consolidation": {
        "positive": [
            "airspace consolidation",
            "a consolidative opacity",
            "lobar consolidation",
            "dense consolidation in the lung",
        ],
        "negative": [
            "no airspace consolidation",
            "no consolidative opacity",
            "no lobar consolidation",
            "no dense consolidation",
        ],
    },
    "pneumonia": {
        "positive": [
            "pneumonia",
            "a focal consolidation consistent with pneumonia",
            "findings suggestive of pneumonia",
            "an infectious infiltrate",
        ],
        "negative": [
            "no pneumonia",
            "no focal consolidation",
            "no evidence of pneumonia",
            "no infectious infiltrate",
        ],
    },
    "atelectasis": {
        "positive": [
            "atelectasis",
            "volume loss consistent with atelectasis",
            "collapsed lung tissue",
            "subsegmental atelectasis",
        ],
        "negative": [
            "no atelectasis",
            "no volume loss",
            "fully expanded lungs",
            "no evidence of atelectasis",
        ],
    },
    "pneumothorax": {
        "positive": [
            "a pneumothorax",
            "a collapsed lung with a visible pleural line",
            "free air in the pleural space",
            "a small apical pneumothorax",
        ],
        "negative": [
            "no pneumothorax",
            "no visible pleural line",
            "no free air in the pleural space",
            "no evidence of pneumothorax",
        ],
    },
    "pleural_effusion": {
        "positive": [
            "a pleural effusion",
            "fluid in the pleural space",
            "blunting of the costophrenic angle",
            "a layering pleural effusion",
        ],
        "negative": [
            "no pleural effusion",
            "no fluid in the pleural space",
            "sharp costophrenic angles",
            "no blunting of the costophrenic angle",
        ],
    },
    "pleural_other": {
        "positive": [
            "pleural thickening",
            "pleural scarring",
            "another pleural abnormality",
            "pleural plaques",
        ],
        "negative": [
            "no pleural thickening",
            "no pleural scarring",
            "no pleural abnormality",
            "no pleural plaques",
        ],
    },
    "fracture": {
        "positive": [
            "a rib fracture",
            "a bony fracture",
            "a fracture of the thoracic skeleton",
            "an acute fracture",
        ],
        "negative": [
            "no rib fracture",
            "no bony fracture",
            "no fracture of the thoracic skeleton",
            "no acute fracture",
        ],
    },
    "support_devices": {
        "positive": [
            "a support device",
            "an indwelling catheter or tube",
            "a pacemaker or other implanted device",
            "a monitoring or life-support device",
        ],
        "negative": [
            "no support devices",
            "no indwelling catheter or tube",
            "no implanted device",
            "no monitoring or life-support device",
        ],
    },
}

# Every registered disease, in CheXpert's own column order -- the default
# screening panel inference.py uses unless a subset is requested.
ALL_DISEASES: List[str] = list(DISEASE_FINDINGS.keys())


def _expand(findings: List[str]) -> List[str]:
    """Cross every finding phrase with every template -> up to
    len(findings) * len(TEMPLATES) phrasings, deduplicated (some finding
    phrases already read as full sentences and can collide with the bare
    "{}" template)."""
    out = set()
    for finding in findings:
        for template in TEMPLATES:
            out.add(template.format(finding))
    return sorted(out)


def get_prompts(disease: str) -> dict:
    """Return {'positive': [...], 'negative': [...]} -- fully expanded
    through the template bank -- for a registered disease."""
    if disease not in DISEASE_FINDINGS:
        raise ValueError(
            f"No prompts registered for '{disease}'. "
            f"Available: {ALL_DISEASES}"
        )
    findings = DISEASE_FINDINGS[disease]
    return {
        "positive": _expand(findings["positive"]),
        "negative": _expand(findings["negative"]),
    }