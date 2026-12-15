
"""
Module 2 -- Radiology Report Parser

Purpose
-------
Parse a doctor's free-text chest X-ray report and determine the status
of the registered findings in prompts.ALL_DISEASES.

Labels
------
 1  = positive / present
-1  = uncertain
 0  = explicitly negative / absent

A disease that is never mentioned is NOT returned by
extract_disease_mentions(). build_labels.py decides how to handle
unmentioned findings.

Important
---------
This remains a rule-based heuristic parser, not a clinical-grade NLP
labeler such as CheXpert Labeler or CheXbert.

Improvements over the previous parser:
- positive / negative / uncertain classification
- negation before AND after the finding
- uncertainty handling
- clause-aware parsing for "but", "however", etc.
- regex word-boundary matching instead of plain .find()
- ignores purely historical mentions
- later mentions override earlier mentions
- backward-compatible extract_positive_diseases()
"""

import re
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from .prompts import ALL_DISEASES, DISEASE_FINDINGS


# ============================================================
# LABELS
# ============================================================

LABEL_POSITIVE = 1
LABEL_UNCERTAIN = -1
LABEL_NEGATIVE = 0


# ============================================================
# NEGATION CUES BEFORE THE FINDING
# ============================================================

NEGATION_PRE_CUES: List[str] = [
    "no radiographic evidence of",
    "no convincing evidence of",
    "no definite evidence of",
    "no evidence of",
    "no evidence for",

    "no signs of",
    "no sign of",
    "no indication of",
    "no findings of",
    "no finding of",

    "negative for",
    "absence of",
    "without",
    "free of",
    "clear of",
    "unremarkable for",

    "neither",

    # Keep generic "no" last
    "no",
]


# ============================================================
# NEGATION CUES AFTER THE FINDING
# ============================================================

NEGATION_POST_CUES: List[str] = [
    "is no longer seen",
    "are no longer seen",
    "no longer present",

    "has completely resolved",
    "has resolved",
    "have resolved",
    "had resolved",
    "is resolved",
    "are resolved",

    "has cleared",
    "have cleared",

    "is not present",
    "are not present",
    "was not present",
    "were not present",

    "not visualized",
    "not identified",
    "not detected",
    "not demonstrated",
    "not evident",
    "not apparent",
    "not observed",
    "not appreciated",
    "not seen",

    "none",
    "is absent",
    "are absent",
    "was absent",
    "were absent",

    "has been excluded",
    "is excluded",
    "was excluded",
]


# ============================================================
# UNCERTAINTY CUES BEFORE THE FINDING
# ============================================================

UNCERTAINTY_PRE_CUES: List[str] = [
    "cannot completely exclude",
    "cannot entirely exclude",
    "cannot exclude",
    "cannot rule out",
    "difficult to exclude",

    "may represent",
    "may reflect",
    "could represent",

    "suspicious for",
    "suggestive of",
    "concerning for",
    "concern for",

    "question of",

    "rule out",
    "r/o",

    "possible",
    "possibly",

    "probable",
    "probably",

    "likely",
    "unlikely",

    "questionable",
    "equivocal",
    "indeterminate",

    "may be",
    "could be",
]


# ============================================================
# UNCERTAINTY CUES AFTER THE FINDING
# ============================================================

UNCERTAINTY_POST_CUES: List[str] = [
    "cannot be completely excluded",
    "cannot be entirely excluded",
    "cannot be excluded",
    "cannot be ruled out",

    "is not excluded",
    "not excluded",

    "is not ruled out",
    "not ruled out",

    "may be present",
    "could be present",

    "is possible",
    "is probable",
    "is suspected",
    "is questionable",
    "is equivocal",
    "is indeterminate",
]


# ============================================================
# HISTORICAL FINDINGS
# ============================================================

HISTORY_PRE_CUES: List[str] = [
    "remote history of",
    "past history of",
    "history of",
]


# Context around matched finding
_PRE_CONTEXT_CHARS = 100
_POST_CONTEXT_CHARS = 80


# ============================================================
# REGEX
# ============================================================

_LEADING_ARTICLE_RE = re.compile(
    r"^(?:a|an|the)\s+",
    flags=re.IGNORECASE
)

_SENTENCE_SPLIT_RE = re.compile(
    r"(?<=[.!?;])\s+|\n+"
)

_NO_CHANGE_RE = re.compile(
    r"\bno\s+(?:significant\s+|interval\s+|appreciable\s+|substantial\s+|marked\s+)*(?:change|changes|difference)\b"
    r"(?:\s+(?:in|of|to|from))?",
    flags=re.IGNORECASE,
)

# Negation should not leak through contrast words.
#
# Example:
# "No pleural effusion, but cardiomegaly is present."
#
# This becomes two separate clauses.
_CONTRAST_RE = re.compile(
    r"\b(?:but|however|although|though|yet|whereas)\b",
    flags=re.IGNORECASE,
)


# ============================================================
# BASIC TEXT HELPERS
# ============================================================

def _normalize_space(text: str) -> str:
    """Lowercase text and collapse repeated whitespace."""
    return re.sub(r"\s+", " ", text.strip().lower())


def _core_phrase(phrase: str) -> str:
    """
    Remove leading article from a disease phrase.

    Example:
        "a pleural effusion"
                 ↓
        "pleural effusion"
    """
    return _LEADING_ARTICLE_RE.sub(
        "",
        _normalize_space(phrase)
    )


# ============================================================
# SAFE PHRASE MATCHING
# ============================================================

@lru_cache(maxsize=None)
def _literal_phrase_regex(phrase: str) -> re.Pattern:
    """
    Create a regex for exact phrase matching with word boundaries.

    Better than:
        sentence.find("edema")

    because it avoids matching disease text inside unrelated words.
    """

    core = _core_phrase(phrase)

    # Plural-aware: "pleural effusions", "opacities", "pneumothoraces",
    # "atelectases" must match their singular phrase-bank entries. Before this
    # fix a plural mention was silently skipped, which turned real positives
    # ("small bilateral pleural effusions") into false NEGATIVE labels.
    words = core.split(" ")
    last = words[-1]
    if last.endswith("y"):
        last_re = re.escape(last[:-1]) + r"(?:y|ies)"
    elif last.endswith("x"):
        last_re = re.escape(last[:-1]) + r"(?:x|xes|ces)"
    elif last.endswith("is"):
        last_re = re.escape(last[:-2]) + r"(?:is|es)"
    elif last.endswith("s"):
        last_re = re.escape(last)
    else:
        last_re = re.escape(last) + r"(?:s|es)?"
    escaped = r"\s+".join([re.escape(w) for w in words[:-1]] + [last_re])

    return re.compile(
        rf"(?<!\w){escaped}(?!\w)",
        flags=re.IGNORECASE
    )


@lru_cache(maxsize=None)
def _cue_regex(cue: str) -> re.Pattern:
    """Create regex for a negation/uncertainty/history cue."""

    cue = _normalize_space(cue)

    escaped = re.escape(cue)
    escaped = escaped.replace(r"\ ", r"\s+")

    return re.compile(
        rf"(?<!\w){escaped}(?!\w)",
        flags=re.IGNORECASE
    )


# ============================================================
# SENTENCE / CLAUSE SPLITTING
# ============================================================

def _sentences(text: str) -> List[str]:
    """Split report into sentences."""

    return [
        part.strip(" ,:")
        for part in _SENTENCE_SPLIT_RE.split(text.strip())
        if part.strip(" ,:")
    ]


def _sentence_clauses(sentence: str) -> List[str]:
    """
    Split contrastive clauses.

    Example:

        No pleural effusion, but pneumonia is present.

    becomes:

        No pleural effusion
        pneumonia is present
    """

    return [
        part.strip(" ,:")
        for part in _CONTRAST_RE.split(sentence)
        if part.strip(" ,:")
    ]


# ============================================================
# CUE SEARCHING
# ============================================================

def _nearest_pre_cue(
    text: str,
    cues: List[str]
) -> Optional[str]:

    best_cue = None
    best_end = -1

    for cue in cues:

        for match in _cue_regex(cue).finditer(text):

            # Cue closest to disease wins
            if match.end() > best_end:
                best_cue = cue
                best_end = match.end()

    return best_cue


def _nearest_post_cue(
    text: str,
    cues: List[str]
) -> Optional[str]:

    best_cue = None
    best_start = None

    for cue in cues:

        match = _cue_regex(cue).search(text)

        if match is not None:

            if best_start is None or match.start() < best_start:
                best_cue = cue
                best_start = match.start()

    return best_cue


# ============================================================
# CLASSIFY ONE FINDING MATCH
# ============================================================

def _classify_match(
    clause: str,
    start: int,
    end: int
) -> Tuple[Optional[int], str, Optional[str]]:

    """
    Determine whether one disease mention is:

        positive   ->  1
        uncertain  -> -1
        negative   ->  0
        historical -> None
    """

    before = clause[
        max(0, start - _PRE_CONTEXT_CHARS):start
    ]
    # "no (interval/significant) change in X" describes stability, not absence.
    before = _NO_CHANGE_RE.sub(" ", before)

    after = clause[
        end:min(len(clause), end + _POST_CONTEXT_CHARS)
    ]

    # --------------------------------------------------------
    # Find relevant cues
    # --------------------------------------------------------

    history_cue = _nearest_pre_cue(
        before,
        HISTORY_PRE_CUES
    )

    neg_pre = _nearest_pre_cue(
        before,
        NEGATION_PRE_CUES
    )

    neg_post = _nearest_post_cue(
        after,
        NEGATION_POST_CUES
    )

    uncertain_pre = _nearest_pre_cue(
        before,
        UNCERTAINTY_PRE_CUES
    )

    uncertain_post = _nearest_post_cue(
        after,
        UNCERTAINTY_POST_CUES
    )

    # --------------------------------------------------------
    # NEGATIVE
    # --------------------------------------------------------

    # Explicit negation gets priority.
    #
    # Example:
    # "No evidence of possible pneumonia"
    #
    # Despite "possible", the overall statement is negative.

    if neg_pre is not None:
        return (
            LABEL_NEGATIVE,
            "negative",
            neg_pre
        )

    if neg_post is not None:
        return (
            LABEL_NEGATIVE,
            "negative",
            neg_post
        )

    # --------------------------------------------------------
    # UNCERTAIN
    # --------------------------------------------------------

    if uncertain_pre is not None:
        return (
            LABEL_UNCERTAIN,
            "uncertain",
            uncertain_pre
        )

    if uncertain_post is not None:
        return (
            LABEL_UNCERTAIN,
            "uncertain",
            uncertain_post
        )

    # --------------------------------------------------------
    # HISTORICAL
    # --------------------------------------------------------

    # Example:
    #
    # "History of pneumonia."
    #
    # This does not prove CURRENT pneumonia.

    if history_cue is not None:
        return (
            None,
            "historical",
            history_cue
        )

    # --------------------------------------------------------
    # POSITIVE
    # --------------------------------------------------------

    return (
        LABEL_POSITIVE,
        "positive",
        None
    )


# ============================================================
# FIND PHRASE MATCHES
# ============================================================

def _candidate_matches(
    clause: str,
    diseases: List[str]
) -> List[tuple]:

    """
    Find all disease phrases occurring in one clause.
    """

    candidates = []
    seen = set()

    for disease in diseases:

        phrases = DISEASE_FINDINGS[disease].get(
            "positive",
            []
        )

        for phrase in phrases:

            pattern = _literal_phrase_regex(phrase)

            for match in pattern.finditer(clause):

                key = (
                    disease,
                    match.start(),
                    match.end()
                )

                if key in seen:
                    continue

                seen.add(key)

                candidates.append(
                    (
                        match.start(),
                        match.end(),
                        disease,
                        phrase
                    )
                )

    # Process findings in textual order
    candidates.sort(
        key=lambda x: (x[0], x[1])
    )

    return candidates


# ============================================================
# MAIN PARSER
# ============================================================

def extract_disease_mentions(
    report_text: str,
    diseases: Optional[List[str]] = None,
) -> Dict[str, dict]:

    """
    Parse a radiology report.

    Returns
    -------
    {
        disease_name: {
            "label": 1 / 0 / -1,
            "status": "positive" / "negative" / "uncertain",
            "matched_phrase": str,
            "cue": str or None,
            "sentence": str,
            "clause": str
        }
    }

    Diseases never mentioned in the report are NOT included.
    """

    if diseases is None:
        diseases = list(ALL_DISEASES)

    # --------------------------------------------------------
    # Validate disease list
    # --------------------------------------------------------

    unknown = [
        d
        for d in diseases
        if d not in DISEASE_FINDINGS
    ]

    if unknown:
        raise ValueError(
            f"Unknown disease(s): {unknown}. "
            f"Available diseases: {ALL_DISEASES}"
        )

    # Every disease needs a phrase bank
    missing_phrase_bank = [
        d
        for d in diseases
        if not DISEASE_FINDINGS[d].get("positive")
    ]

    if missing_phrase_bank:
        raise ValueError(
            "No positive phrase bank defined for: "
            f"{missing_phrase_bank}"
        )

    found: Dict[str, dict] = {}

    # --------------------------------------------------------
    # Parse report
    # --------------------------------------------------------

    for sentence in _sentences(report_text):

        for clause in _sentence_clauses(sentence):

            candidates = _candidate_matches(
                clause,
                diseases
            )

            for (
                start,
                end,
                disease,
                phrase
            ) in candidates:

                label, status, cue = _classify_match(
                    clause,
                    start,
                    end
                )

                # Historical-only mention:
                #
                # "History of pneumonia"
                #
                # Do not use as current disease evidence.
                if label is None:
                    continue

                # Later mentions overwrite earlier mentions.
                #
                # Since build_labels.py puts:
                #
                # FINDINGS first
                # IMPRESSION second
                #
                # the Impression can override earlier Findings.

                found[disease] = {
                    "label": label,
                    "status": status,
                    "matched_phrase": phrase,
                    "cue": cue,
                    "sentence": sentence.strip(),
                    "clause": clause.strip(),
                }

    return found


# ============================================================
# BACKWARD-COMPATIBLE FUNCTION
# ============================================================

def extract_positive_diseases(
    report_text: str,
    diseases: Optional[List[str]] = None,
) -> Dict[str, dict]:

    """
    Compatibility wrapper for older Module 2 code.

    Returns only findings whose final label is +1.
    """

    mentions = extract_disease_mentions(
        report_text,
        diseases=diseases
    )

    return {
        disease: info
        for disease, info in mentions.items()
        if info["label"] == LABEL_POSITIVE
    }