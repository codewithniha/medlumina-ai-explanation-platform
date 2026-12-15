"""
Module 3 -- Automated Report Generation Module
FE-2: Generate structured reports from X-ray images when doctor's
reports are not provided.

Per the Scope section, this is the Report Generation Module's whole
reason to exist: "The Report Generation Module produces a structured
preliminary report when no doctor's report is supplied." Accordingly
`generate_report()` below takes NO report_text parameter at all -- unlike
Module 2's `generate()` / Module 5's `explain()`, which handle a Case 2
(image + existing report) alongside their Case 1, Module 3 only ever
runs Case 1. When a doctor's report already exists, this module simply
doesn't run for that session; there is nothing here to disable.

WHY THIS MODULE DOESN'T DRAW ON THE X-RAY
--------------------------------------------------------------------------
Overlaying circles/heat-maps/annotations on the image is explicitly
Module 5's job (Visual Explanation Module FE-2/FE-3: "overlay highlighted
regions... annotate... with text labels"), not Module 3's. Module 3
produces the TEXT report that describes the same underlying detections
-- the two modules are two different views (image vs. report) of one
shared Module 2 analysis, not a pipeline where one feeds the other's
pixels. Duplicating image annotation here would mean two independently-
maintained drawing implementations that can silently drift apart; keeping
Module 3 text/JSON-only avoids that.

SECTIONS
--------------------------------------------------------------------------
TECHNIQUE / COMPARISON / FINDINGS / IMPRESSION mirrors the four sections
a real chest radiograph report conventionally uses, which is also
directly useful for whoever consumes this text next: Module 6 (Concept-
Based Explanation) needs named, structured findings, and Module 4 (RAG
question answering) indexes exactly this kind of structured text as
session context (see the Scope section: "indexes the session's report,
medicines and symptoms").
"""

from typing import Dict, List, Optional

from .config3 import URGENT_DISEASES
from .findings_characterizer import CharacterizedFinding

DISCLAIMER = (
    "This is an automated preliminary screening report generated in the absence of a "
    "physician's report. It is not a confirmed diagnosis. Clinical correlation and "
    "review by a qualified radiologist or physician is required before any treatment "
    "decision is made."
)


def _technique_section(diseases_screened: List[str], prob_threshold: float) -> str:
    return (
        "Single frontal chest radiograph evaluated by automated multimodal screening "
        f"(Module 2 -- BioViL-T vision-language alignment; zero-shot, linear-probe, or "
        f"hybrid CTR scoring, whichever was available per condition) across "
        f"{len(diseases_screened)} screened condition(s), with abnormality regions "
        "localized via phrase-grounding heatmap analysis (Module 3) for every condition "
        f"scoring above a probability of {prob_threshold:.2f}."
    )


def _comparison_section() -> str:
    return "None. No prior imaging study was supplied to this system for comparison."


def _findings_section(findings: List[CharacterizedFinding], diseases_screened: List[str]) -> str:
    if not findings:
        return (
            f"No radiographic evidence of acute cardiopulmonary abnormality among the "
            f"{len(diseases_screened)} condition(s) screened; every condition scored at or "
            f"below the reporting threshold."
        )
    lines = [f"{i}. {f.sentence}" for i, f in enumerate(findings, start=1)]
    return "\n".join(lines)


def _impression_section(findings: List[CharacterizedFinding], diseases_screened: List[str]) -> str:
    if not findings:
        return (
            "No acute cardiopulmonary abnormality detected by automated screening. "
            + DISCLAIMER
        )

    ranked_names = [f"{f.display_name} ({f.positive_prob * 100:.1f}%)" for f in findings]
    if len(ranked_names) == 1:
        summary = f"Findings most consistent with {ranked_names[0]}."
    else:
        summary = (
            f"Findings most consistent with {ranked_names[0]}, together with "
            f"{len(ranked_names) - 1} additional finding(s): {', '.join(ranked_names[1:])}."
        )

    urgent = [f.display_name for f in findings if f.disease in URGENT_DISEASES]
    urgent_note = ""
    if urgent:
        urgent_note = (
            f" Given the detection of {', '.join(urgent)}, prompt clinical correlation is "
            "recommended rather than routine follow-up."
        )

    return f"{summary}{urgent_note} " + DISCLAIMER


def _pretty(names) -> str:
    return ", ".join(n.replace("_", " ") for n in names)


def generate_report(
    findings: List[CharacterizedFinding],
    diseases_screened: List[str],
    prob_threshold: float,
    possible: Optional[List[str]] = None,
    not_assessed: Optional[List[str]] = None,
) -> Dict[str, str]:
    """
    :param findings: `findings_characterizer.characterize()` output,
        already ranked highest-confidence first.
    :param diseases_screened: every disease this run screened (used only
        for the "N of M screened" phrasing).
    :param prob_threshold: forwarded only for the TECHNIQUE section's
        wording -- the actual filtering already happened in
        `characterize()`.
    :return: {"technique", "comparison", "findings_section",
        "impression_section", "full_report"}.
    """
    technique = _technique_section(diseases_screened, prob_threshold)
    trust_mode = possible is not None or not_assessed is not None
    if trust_mode:
        technique = (
            "Single frontal chest radiograph evaluated by automated multimodal screening (Module 2 -- "
            f"BioViL-T embedding with calibrated, cross-validated decision heads) across {len(diseases_screened)} "
            "condition(s). A finding is reported only if its model is validated and its calibrated probability "
            "reaches that finding's own high-specificity operating point; abnormality regions are localized via "
            "phrase-grounding heatmap analysis (Module 3)."
        )
    comparison = _comparison_section()
    findings_text = _findings_section(findings, diseases_screened)
    impression = _impression_section(findings, diseases_screened)
    if trust_mode and not findings:
        impression = ("No validated finding reached its reporting threshold. This does not exclude disease"
                      + (" (some conditions were not assessed)." if not_assessed else ".") + " " + DISCLAIMER)

    if possible:
        findings_text += f"\nPossible, lower confidence (not described further): {_pretty(possible)}."
    if not_assessed:
        findings_text += (f"\nNot assessed (no validated model; neither confirmed nor excluded): "
                          f"{_pretty(not_assessed)}.")
        if not findings:
            findings_text = findings_text.replace(
                "No radiographic evidence of acute cardiopulmonary abnormality among the "
                f"{len(diseases_screened)} condition(s) screened; every condition scored at or "
                "below the reporting threshold.",
                "No validated finding reached its reporting threshold.")

    full_report = (
        "AUTOMATED CHEST X-RAY REPORT\n"
        "(Module 3 -- Automated Report Generation, built on Module 2's BioViL-T analysis)\n\n"
        f"TECHNIQUE:\n{technique}\n\n"
        f"COMPARISON:\n{comparison}\n\n"
        f"FINDINGS:\n{findings_text}\n\n"
        f"IMPRESSION:\n{impression}\n"
    )
    return {
        "technique": technique,
        "comparison": comparison,
        "findings_section": findings_text,
        "impression_section": impression,
        "full_report": full_report,
    }