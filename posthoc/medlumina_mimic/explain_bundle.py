"""
Dual-audience explanation + hand-off bundle (serves scope: Modules 4 and 6).

ONE analysis -> ONE machine-readable case bundle -> TWO registers:
  * clinical : full terminology, scores, thresholds, report/model concordance
  * patient  : plain language, hedged, built ONLY from the doctor's report when
               one exists (the tool never contradicts or replaces the doctor)

The bundle (`medlumina.case.v1`) is what Module 4 (RAG) should index as
grounding context and what Module 6 (concept-based explanation) consumes:
each concept has a name, a calibrated score, a status, a plain-language
equivalent and the image regions that support it.
"""
import re
from typing import Dict, List, Optional

CONCEPTS = {
    "enlarged_cardiomediastinum": ("Enlarged cardiomediastinal silhouette",
        "the central area of the chest (the heart and the large blood vessels) is wider than expected", False),
    "cardiomegaly": ("Cardiomegaly", "the heart is larger than usual", False),
    "lung_opacity": ("Lung opacity",
        "part of the lung looks cloudier or whiter than normal (this can have many causes)", False),
    "lung_lesion": ("Lung lesion", "there is a small spot or lump in the lung that needs a closer look", False),
    "edema": ("Pulmonary edema", "there is extra fluid in the lungs", False),
    "consolidation": ("Consolidation",
        "an area of the lung is filled with fluid or other material instead of air", False),
    "pneumonia": ("Pneumonia", "there is a lung infection (pneumonia)", False),
    "atelectasis": ("Atelectasis", "part of the lung is partly collapsed or not fully expanded", False),
    "pneumothorax": ("Pneumothorax",
        "air is trapped between the lung and the chest wall (a collapsed lung)", True),
    "pleural_effusion": ("Pleural effusion", "there is fluid in the thin space around the lung", False),
    "pleural_other": ("Pleural abnormality", "something unusual is present on the lining around the lungs", False),
    "fracture": ("Fracture", "a bone has a break or crack", False),
    "support_devices": ("Support device", "a medical device such as a tube, line or pacemaker is visible", False),
}

DISCLAIMER = ("Research prototype. Not a medical device. It explains findings and never replaces a radiologist "
              "or physician; clinical correlation is required.")
LIMITS = ["Scores are agreement with automatic report-derived labels, not radiologist ground truth.",
          "Regions show where the model's attention is strongest, not a lesion outline.",
          "Findings marked not_assessed have no validated model and are never stated as present or absent."]

PRESENT, POSSIBLE, NOT_DETECTED, NOT_ASSESSED = "present", "possible", "not_detected", "not_assessed"


def name_of(d):
    return CONCEPTS.get(d, (d.replace("_", " ").title(), "", False))[0]


def concordance(report_mentions: Dict[str, dict], decisions: Dict[str, dict]) -> Dict[str, str]:
    """Doctor's report vs. model, per finding. report_mentions = report_parser.extract_disease_mentions()."""
    out = {}
    for d, dec in decisions.items():
        rep = (report_mentions.get(d) or {}).get("status", "not_mentioned")
        st = dec.get("status", NOT_ASSESSED)
        if rep == "positive":
            out[d] = ("agree" if st in (PRESENT, POSSIBLE) else
                      "report_finding_not_supported_by_model" if st == NOT_DETECTED else "cannot_verify")
        elif rep == "uncertain":
            out[d] = "report_uncertain"
        elif st == PRESENT:
            out[d] = "model_flag_not_in_report"
        elif rep == "negative" and st == POSSIBLE:
            out[d] = "weak_model_signal_report_negative"
    return out


def _norm_regions(regions, canvas_px):
    out = []
    for r in regions or []:
        x0, y0, x1, y1 = r["bbox_xyxy"]
        c = float(canvas_px or 1)
        out.append(dict(bbox_norm=[round(x0 / c, 4), round(y0 / c, 4), round(x1 / c, 4), round(y1 / c, 4)],
                        area_frac=round(r["area_px"] / (c * c), 4)))
    return out


def build_case_bundle(image_id: str, decisions: Dict[str, dict], regions: Optional[Dict[str, list]] = None,
                      canvas_px: Optional[int] = None, report_text: Optional[str] = None,
                      report_mentions: Optional[Dict[str, dict]] = None) -> dict:
    """decisions: Module2Pipeline.screen()['findings'] (needs status, positive_prob, validated, method)."""
    mode = "image_and_report" if report_text else "image_only"
    report_mentions = report_mentions or {}
    conc = concordance(report_mentions, decisions) if report_text else {}
    concepts = []
    for d, dec in decisions.items():
        rep = (report_mentions.get(d) or {}).get("status")
        st = dec.get("status", NOT_ASSESSED)
        keep = (rep in ("positive", "uncertain")) if report_text and rep in ("positive", "uncertain") else st in (PRESENT, POSSIBLE)
        if not keep:
            continue
        validated = bool(dec.get("validated"))
        concepts.append(dict(
            key=d, clinical_term=name_of(d), plain_language=CONCEPTS.get(d, ("", "this finding", False))[1],
            urgent=CONCEPTS.get(d, ("", "", False))[2],
            source=("both" if rep in ("positive", "uncertain") and st in (PRESENT, POSSIBLE)
                    else "doctor_report" if rep in ("positive", "uncertain") else "model"),
            report_status=rep or "not_mentioned", model_status=st,
            score=(round(dec["positive_prob"], 4) if validated and dec.get("positive_prob") is not None else None),
            validated=validated, method=dec.get("method"), concordance=conc.get(d),
            evidence_sentence=(report_mentions.get(d) or {}).get("sentence"),
            regions=_norm_regions((regions or {}).get(d), canvas_px)))
    concepts.sort(key=lambda c: (-(c["score"] or 0), c["key"]))
    bundle = dict(schema="medlumina.case.v1", image_id=image_id, mode=mode, concepts=concepts,
                  not_assessed=[d for d, v in decisions.items() if v.get("status") == NOT_ASSESSED],
                  model_flags_not_in_report=[d for d, v in conc.items() if v == "model_flag_not_in_report"],
                  disclaimer=DISCLAIMER, limits=LIMITS)
    bundle["registers"] = dict(clinical=render_clinical(bundle), patient=render_patient(bundle))
    return bundle


def render_clinical(b: dict) -> str:
    L = [f"CLINICAL VIEW  ({b['mode'].replace('_', ' ')}; case {b['image_id']})"]
    if not b["concepts"]:
        L.append("No finding reached the reporting threshold.")
    for c in b["concepts"]:
        s = "no validated score" if c["score"] is None else f"calibrated score {c['score']:.2f}"
        extra = f"; report: {c['report_status']}; concordance: {c['concordance']}" if b["mode"] == "image_and_report" else ""
        reg = f"; {len(c['regions'])} region(s)" if c["regions"] else ""
        L.append(f"- {c['clinical_term']}: model {c['model_status']} ({s}){extra}{reg}")
    if b["model_flags_not_in_report"]:
        L.append("Second-opinion flags (model-only, please review): " +
                 ", ".join(name_of(d) for d in b["model_flags_not_in_report"]))
    if b["not_assessed"]:
        L.append("Not assessed (no validated model): " + ", ".join(name_of(d) for d in b["not_assessed"]))
    L.append(b["disclaimer"])
    return "\n".join(L)


def render_patient(b: dict) -> str:
    cs = b["concepts"]
    if b["mode"] == "image_and_report":
        cs = [c for c in cs if c["report_status"] in ("positive", "uncertain")]
        head = "Your doctor's report mentions the following. Here it is in everyday words:"
    else:
        cs = [c for c in cs if c["model_status"] in (PRESENT, POSSIBLE)]
        head = ("No doctor's report was provided, so this is only an automatic first look. "
                "It is not a diagnosis.")
    L = [head]
    if not cs:
        L.append("The automatic check did not pick out any of the findings it can assess. "
                 "This does not rule anything out.")
    for c in cs:
        if c["report_status"] == "positive":
            line = f"the report says {c['plain_language']}."
        elif c["report_status"] == "uncertain" or c["model_status"] == POSSIBLE:
            line = f"it is possible that {c['plain_language']}, but this is not certain."
        else:
            line = f"the automatic check suggests {c['plain_language']}."
        L.append(f"- {c['clinical_term']}: {line}")
    if any(c["urgent"] and (c["model_status"] == PRESENT or c["report_status"] == "positive") for c in cs):
        L.append("Because this kind of finding can need quick attention, please contact your doctor soon.")
    L.append("Please talk to your doctor about what this means for you. This tool cannot replace your doctor.")
    return "\n".join(L)


def _syllables(w):
    w = re.sub(r"[^a-z]", "", w.lower())
    if not w:
        return 0
    n = len(re.findall(r"[aeiouy]+", w)) - (1 if w.endswith("e") and not w.endswith("le") else 0)
    return max(1, n)


def reading_grade(text: str) -> float:
    """Flesch-Kincaid grade level (approximate)."""
    sents = [s for s in re.split(r"[.!?\n]+", text) if s.strip()]
    words = re.findall(r"[A-Za-z']+", text)
    if not sents or not words:
        return float("nan")
    syl = sum(_syllables(w) for w in words)
    return round(0.39 * len(words) / len(sents) + 11.8 * syl / len(words) - 15.59, 1)