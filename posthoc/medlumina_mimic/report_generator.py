"""
Module 2 -- Vision-Language Alignment Module
Report text for CASE 1 (X-ray given alone, no doctor's report).

Per the corrected requirement, when only an X-ray is given, this module
predicts disease AND generates a report of the X-ray -- not just the
one-line `_explain()` string inference.py's older screen() method
produces. This file builds a fuller, structured (Findings / Impression)
report directly from Module 2's own per-disease findings dict -- the
exact same `positive_prob`/`method` numbers already computed by
Module2Pipeline._score_disease(), nothing invented beyond them.

This is NOT the project's Module 3 (Automated Report Generation Module) --
Module 3 is separately scoped for a proper language-generation component
over detected abnormalities. This generator exists so Module 2's
image-only case is already a complete, readable deliverable on its own
while Module 3 is built, exactly the same relationship the old
`_explain()` docstring described for its one-line version.
"""

from typing import Dict, List


def _display(disease: str) -> str:
    """'pleural_effusion' -> 'Pleural Effusion'."""
    return disease.replace("_", " ").title()


def _trust_report(per_disease, positive_diseases, diseases_screened) -> Dict[str, str]:
    """Report built from the shared decision layer (trust.py): findings are stated only
    when validated AND above their operating point; everything else is labelled honestly."""
    key = lambda d: per_disease[d].get("rank_score", per_disease[d]["positive_prob"])
    present = sorted(positive_diseases, key=key, reverse=True)
    possible = sorted([d for d in diseases_screened if per_disease[d].get("status") == "possible"], key=key, reverse=True)
    n_na = [d for d in diseases_screened if per_disease[d].get("status") == "not_assessed"]
    assessed = len(diseases_screened) - len(n_na)

    if present:
        lines = [f"- {_display(d)}: PRESENT (calibrated probability {per_disease[d]['positive_prob'] * 100:.0f}%, "
                 f"reporting threshold {per_disease[d]['threshold'] * 100:.0f}%)" for d in present]
        findings = (f"Automated screening reports {len(present)} finding(s) as present among the {assessed} "
                    f"conditions this system is validated for:\n" + "\n".join(lines))
    else:
        findings = (f"No finding reached its reporting threshold among the {assessed} conditions this "
                    f"system is validated for.")
    if possible:
        findings += ("\nPossible, lower confidence (not circled): " +
                     ", ".join(f"{_display(d)} ({per_disease[d]['positive_prob'] * 100:.0f}%)" for d in possible))
    if n_na:
        findings += ("\nNot assessed (no validated model, so neither confirmed nor excluded): " +
                     ", ".join(_display(d) for d in n_na))

    impression = (
        (f"Findings most consistent with {_display(present[0])}"
         + (f", together with {len(present) - 1} additional finding(s)" if len(present) > 1 else "") + ". "
         if present else "No validated finding reached its reporting threshold. This does not exclude disease. ")
        + ("Circled regions show where the model's attention is strongest. " if present else "")
        + "This is an automated screening aid, not a diagnosis -- review by a qualified radiologist is required."
    )
    full_report = ("AUTOMATED CHEST X-RAY SCREENING REPORT\n(Module 2 -- BioViL-T, calibrated and validated)\n\n"
                   f"FINDINGS:\n{findings}\n\nIMPRESSION:\n{impression}\n")
    return {"findings_section": findings, "impression_section": impression, "full_report": full_report}


def generate_findings_report(
    per_disease: Dict[str, dict],
    positive_diseases: List[str],
    diseases_screened: List[str],
) -> Dict[str, str]:
    """
    :param per_disease: {disease: {"positive_prob": float, "method": str, ...}}
        -- Module2Pipeline._score_disease()'s output for every screened disease.
    :param positive_diseases: diseases whose positive_prob is above this
        module's encircling cutoff (see inference.py's generate(),
        `prob_threshold`, default 0.50) -- these are the ones actually
        reported as findings and circled on the annotated image.
    :param diseases_screened: every disease this pipeline instance
        screens (Module2Pipeline.diseases) -- used only for the
        "X of Y screened" phrasing below.
    :return: {"findings_section": str, "impression_section": str, "full_report": str}
    """
    if any(v.get("status") for v in per_disease.values()):
        return _trust_report(per_disease, positive_diseases, diseases_screened)

    ranked = sorted(positive_diseases, key=lambda d: per_disease[d]["positive_prob"], reverse=True)

    if not ranked:
        findings = (
            f"No abnormal findings were identified among the {len(diseases_screened)} "
            f"conditions screened by this system; every condition scored below the "
            f"reporting threshold."
        )
        impression = "No acute cardiopulmonary abnormality detected by automated screening."
    else:
        lines = [
            f"- {_display(d)}: confidence {per_disease[d]['positive_prob'] * 100:.1f}% "
            f"(method: {per_disease[d]['method']})"
            for d in ranked
        ]
        findings = (
            f"Automated screening of this chest X-ray identified findings consistent with "
            f"{len(ranked)} of the {len(diseases_screened)} screened condition(s):\n"
            + "\n".join(lines)
        )
        top = ranked[0]
        extra = f", together with {len(ranked) - 1} additional finding(s)" if len(ranked) > 1 else ""
        impression = (
            f"Findings most consistent with {_display(top)} "
            f"({per_disease[top]['positive_prob'] * 100:.1f}% confidence){extra}. "
            "Circled regions on the annotated image indicate where the model's attention "
            "concentrated for each reported finding. This is an automated screening aid, "
            "not a confirmed diagnosis -- clinical correlation and review by a qualified "
            "radiologist is required."
        )

    full_report = (
        "AUTOMATED CHEST X-RAY SCREENING REPORT\n"
        "(Module 2 -- Vision-Language Alignment, BioViL-T)\n\n"
        f"FINDINGS:\n{findings}\n\n"
        f"IMPRESSION:\n{impression}\n"
    )
    return {
        "findings_section": findings,
        "impression_section": impression,
        "full_report": full_report,
    }