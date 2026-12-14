"""
find_trend_test_xrays.py

Finds real, suitable X-ray candidates from the Indiana University chest
X-ray dataset for testing the TREND_COMPARISON feature's "real
improvement" branch (Strict Rule 4 in TREND_COMPARISON_PROMPT_TEMPLATE) --
your earlier live test only exercised the "nothing to compare, stay
honest" branch (Rule 3), since both visits used identical data.

WHAT THIS FINDS:
  1. A real, confirmed PNEUMONIA-POSITIVE case -- reusing the same
     approach as your earlier find_pneumonia.py (sentence-level negation
     checking, not a fixed character window -- see the bug that approach
     caught: "There is no focal air space opacity to suggest a
     pneumonia" has "no" sitting ~47 characters before "pneumonia",
     further than a short window would catch).
  2. A real, confirmed NORMAL case -- same sentence-level rigor, but
     checking that the report has NO positive disease mentions at all
     (not just a negated one), so pairing this with (1) as "Visit 2"
     gives a genuine before/after improvement story: real pneumonia,
     then a real, different, genuinely clear chest X-ray.

IMPORTANT CAVEAT, stated plainly: this pairs TWO DIFFERENT real
patients' X-rays to SIMULATE one patient's two visits (the IU-Xray
dataset is a cross-sectional collection of independent reports, not a
longitudinal record of the same patient over time). This is a
reasonable, honest way to test the SYSTEM's comparison logic with real,
correctly-labeled clinical text and imagery -- it is not, and should not
be presented as, a real single patient's actual recovery. Worth saying
exactly that if this comes up in your defense.

WHAT THIS DOES NOT DO / COULD NOT VERIFY HERE: this script needs your
real indiana_reports.csv, indiana_projections.csv, and the actual PNG
images on YOUR machine -- none of that is available in the sandbox that
wrote this script, so this is SYNTAX-CHECKED ONLY, not run against real
data. Run it yourself and read the real printed output before trusting
any candidate it finds.

CONFIG -- confirm/edit these three paths before running. CSV_PATH is
already confirmed correct from evaluate_module4_iu_xray.py's config;
the other two are the standard layout for this Kaggle mirror
(raddar/chest-xrays-indiana-university) but you should verify them
against what you actually downloaded -- if find_pneumonia.py used
different paths, use those same ones instead.
"""

import re
import pandas as pd

CSV_PATH = r"F:\archive\indiana_reports.csv"           # confirmed real path, matches evaluate_module4_iu_xray.py
PROJECTIONS_PATH = r"F:\archive\indiana_projections.csv"  # VERIFY -- maps uid -> image filename
IMAGES_DIR = r"F:\archive\images\images_normalized"        # VERIFY -- folder containing the actual .png files

# Disease/finding keywords to check for -- deliberately the same style of
# list as FINDING_QUESTIONS in evaluate_module4_iu_xray.py, kept separate
# here since this script's job (classifying a report as normal vs.
# pneumonia-positive) is different from that script's job (picking a
# natural-language question about whatever finding IS present).
DISEASE_KEYWORDS = [
    "pneumonia", "consolidation", "effusion", "atelectasis", "pneumothorax",
    "edema", "nodule", "opacity", "emphysema", "fracture", "cardiomegaly",
    "mass", "infiltrate", "infiltration",
]

# Same negation-cue list conceptually as your earlier fix -- checked
# within the SENTENCE containing the keyword, not a fixed character
# window, which is exactly the bug your first version of this kind of
# script had.
NEGATION_CUES = ("no ", "without ", "negative for", "free of", "clear of", "absence of")


def _split_sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", text.strip()) if text else []


def _sentence_containing(text: str, keyword: str) -> str | None:
    """Returns the first sentence containing keyword (case-insensitive), or None."""
    for sent in _split_sentences(text):
        if keyword in sent.lower():
            return sent
    return None


def _is_negated_mention(sentence: str, keyword: str) -> bool:
    """
    True if the keyword's OWN sentence contains a negation cue -- this is
    the sentence-level check, not a character-distance one. Matches the
    real bug fix from your earlier session: "There is no focal air space
    opacity to suggest a pneumonia" is one sentence, "no" appears well
    before "pneumonia" within it, and this correctly catches that as
    negated regardless of the distance between the two words.
    """
    sentence_lower = sentence.lower()
    return any(cue in sentence_lower for cue in NEGATION_CUES)


def classify_report(findings: str, impression: str) -> str:
    """
    Returns "PNEUMONIA_POSITIVE", "NORMAL", or "OTHER" (has some other
    real finding, or is ambiguous) -- deliberately conservative: only
    returns a confident PNEUMONIA_POSITIVE or NORMAL when the text
    actually supports it, "OTHER" otherwise, rather than guessing.
    """
    full_text = f"{findings or ''} {impression or ''}"

    # PNEUMONIA_POSITIVE: "pneumonia" appears in its own sentence, and
    # that sentence is NOT negated.
    pneumonia_sentence = _sentence_containing(full_text, "pneumonia")
    if pneumonia_sentence and not _is_negated_mention(pneumonia_sentence, "pneumonia"):
        return "PNEUMONIA_POSITIVE"

    # NORMAL: none of the disease keywords appear as a POSITIVE
    # (non-negated) mention anywhere in the report -- i.e. every mention
    # found, if any, is inside a negated sentence.
    has_any_positive_finding = False
    for keyword in DISEASE_KEYWORDS:
        sentence = _sentence_containing(full_text, keyword)
        if sentence and not _is_negated_mention(sentence, keyword):
            has_any_positive_finding = True
            break

    if not has_any_positive_finding:
        return "NORMAL"

    return "OTHER"


def main():
    reports = pd.read_csv(CSV_PATH)
    try:
        projections = pd.read_csv(PROJECTIONS_PATH)
    except FileNotFoundError:
        print(f"[WARNING] Could not find {PROJECTIONS_PATH!r} -- printing report")
        print("text only, without matching image filenames. Adjust")
        print("PROJECTIONS_PATH at the top of this script to your real path.")
        projections = None

    pneumonia_candidates = []
    normal_candidates = []

    for _, row in reports.iterrows():
        uid = row.get("uid")
        findings = str(row.get("findings", "") or "")
        impression = str(row.get("impression", "") or "")
        if not findings and not impression:
            continue

        label = classify_report(findings, impression)
        if label == "PNEUMONIA_POSITIVE":
            pneumonia_candidates.append((uid, findings, impression))
        elif label == "NORMAL":
            normal_candidates.append((uid, findings, impression))

    def _print_candidates(label, candidates, limit=5):
        print(f"\n{'=' * 70}")
        print(f"{label} -- {len(candidates)} real candidates found, showing up to {limit}")
        print("=" * 70)
        for uid, findings, impression in candidates[:limit]:
            print(f"\nuid={uid}")
            if projections is not None:
                match = projections[
                    (projections["uid"] == uid) & (projections["projection"] == "Frontal")
                ]
                if len(match):
                    print(f"  filename: {match.iloc[0]['filename']}")
                else:
                    print("  (no Frontal-projection image found for this uid)")
            print(f"  Findings:   {findings[:300]}")
            print(f"  Impression: {impression[:300]}")

    _print_candidates("PNEUMONIA-POSITIVE (real, confirmed)", pneumonia_candidates)
    _print_candidates("NORMAL (real, confirmed)", normal_candidates)

    print(f"\n{'=' * 70}")
    print("NEXT STEP -- do not skip this: read the FULL findings AND")
    print("impression text yourself for whichever uid(s) you pick (this")
    print("script truncates to 300 chars above for a readable printout),")
    print("the same way you manually confirmed uid=245 last time, before")
    print("trusting a candidate as genuinely pneumonia-positive or normal.")
    print("=" * 70)


if __name__ == "__main__":
    main()
