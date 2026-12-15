"""
Module 3 -- Automated Report Generation Module
FE-3 (characteristics component): a short radiological descriptor for
each registered disease, modulated by how confident Module 2's own score
was -- "a subtle, borderline opacity" reads very differently from "a
well-defined, high-confidence opacity", and both are more honest than
reporting only a bare percentage.

WHY A PHRASE BANK, NOT A GENERATED SENTENCE FROM AN LLM
--------------------------------------------------------------------------
The project's Tools and Technologies table reserves free-text generation
(MedGemma, via llm_client.py) for Module 4's question-answering, over
RAG-grounded context. Module 3 runs with no report text and no retrieval
context to ground a generative model against -- inventing descriptive
prose from a language model here would risk exactly the kind of
unsupported, invented clinical detail the rest of this project is
careful to avoid (see biomarker_localization.py's "right honesty level"
framing, repeated in this module's own anatomy.py and size.py). A closed
phrase bank keyed to a real, computed number (Module 2's `positive_prob`)
is fully deterministic and auditable -- the same score always produces
the same wording, and every word traces back to a number this pipeline
actually computed.

Each disease has exactly one base descriptor phrase (not several
templates to rotate through) -- report language should be
consistent from run to run for the same finding, unlike prompts.py's
DISEASE_FINDINGS bank (Module 2), which deliberately wants VARIED
phrasings to average over for embedding robustness. Those are different
jobs: prompts.py's phrases are inputs to a similarity computation;
this file's phrases are the OUTPUT shown to a reader.
"""

from typing import List, Tuple

from .config3 import CONFIDENCE_TIERS

# {disease: base descriptor phrase, written to slot directly after a
# confidence-tier adjective, e.g. "{tier} " + phrase -> "probable airspace
# consolidation"}. Kept to one phrase per disease, deliberately plain --
# see module docstring for why this isn't several rotating templates.
DESCRIPTOR = {
    "enlarged_cardiomediastinum": "widening of the cardiomediastinal contour",
    "cardiomegaly": "enlargement of the cardiac silhouette",
    "lung_opacity": "an area of increased lung opacity",
    "lung_lesion": "a focal pulmonary lesion",
    "edema": "an interstitial and vascular pattern consistent with pulmonary edema",
    "consolidation": "airspace consolidation",
    "pneumonia": "a consolidative infiltrate consistent with pneumonia",
    "atelectasis": "volume loss consistent with atelectasis",
    "pneumothorax": "a visible pleural line consistent with pneumothorax",
    "pleural_effusion": "blunting consistent with a pleural effusion",
    "pleural_other": "a pleural surface abnormality",
    "fracture": "a lucency/discontinuity consistent with a fracture",
    "support_devices": "a support device projecting over the chest",
}
_DEFAULT_DESCRIPTOR = "a finding"


def confidence_tier(positive_prob: float) -> str:
    """positive_prob in [0, 1] -- Module 2's own calibrated/probe/hybrid
    score, whichever was actually used (see the `method` field Module 2
    already reports). Returns the matching CONFIDENCE_TIERS adjective."""
    for cutoff, label in CONFIDENCE_TIERS:
        if positive_prob < cutoff:
            return label
    return CONFIDENCE_TIERS[-1][1]  # unreachable given the >1.0-bounded last entry


def describe_characteristic(disease: str, positive_prob: float) -> dict:
    """
    :param disease: registered Module 2 disease key.
    :param positive_prob: Module 2's `findings[disease]["positive_prob"]`.
    :return: {"tier": str, "phrase": str}. `phrase` is ready to use
        directly as the grammatical subject of a findings-section
        sentence, e.g. "A probable enlargement of the cardiac silhouette".
    """
    tier = confidence_tier(positive_prob)
    base = DESCRIPTOR.get(disease, _DEFAULT_DESCRIPTOR)
    # The descriptors start with their own article ("an area of...", "a focal lesion").
    # Stripping it first fixes the old output "A probable an area of increased lung opacity".
    for art in ("an ", "a "):
        if base.startswith(art):
            base = base[len(art):]
            break
    phrase = f"A {tier} {base}"
    return {"tier": tier, "phrase": phrase}


def registered_diseases_missing_descriptor(all_diseases: List[str]) -> List[str]:
    """Diagnostic helper (used by self_test.py and the CLI's --check-config
    flag): any Module 2 disease key without its own DESCRIPTOR/STRUCTURE_NOUN
    entry silently falls back to a generic phrase rather than breaking
    report generation (see describe_characteristic() and
    anatomy.get_structure_noun()) -- this just surfaces which ones, so a
    disease newly added to Module 2's prompts.py doesn't quietly ship with
    generic wording forever."""
    return [d for d in all_diseases if d not in DESCRIPTOR]