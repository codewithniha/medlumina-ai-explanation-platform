"""Local retrieval over records, with no outbound model or report transmission."""
import json
import re
from contextlib import closing
from difflib import SequenceMatcher
from pathlib import Path

from auth_core import open_db
from medlumina_mimic.explain_bundle import CONCEPTS
from private_rag import retrieve, select_evidence
from rag_reindex import build_chunks, report_chunks
from session_store import get_explanation_level, log_turn

REPORT_SOURCES = ("doctor_report", "xray_finding")
MEDICINES = json.loads((Path(__file__).resolve().parents[2] / "lib" / "medicine-references.json").read_text())


FINDING_NAMES = {key: {key.replace("_", " "), name.lower()} for key, (name, _, _) in CONCEPTS.items()}
FINDING_NAMES["cardiomegaly"].update({"enlarged heart", "heart enlargement"})
FINDING_NAMES["pleural_effusion"].update({"fluid around the lung", "fluid around the lungs"})
FINDING_NAMES["edema"].update({"fluid in the lungs", "fluid in the lung"})
DEFINITION = re.compile(r"(?:what (?:is|are|s) (?:an? )?(.+)|what does (.+) mean|(?:define|meaning of) (.+))")
CARDIOMEGALY_SOURCE = "https://www.mayoclinic.org/diseases-conditions/enlarged-heart/symptoms-causes/syc-20355436"
PNEUMONIA_SOURCE = "https://www.nhlbi.nih.gov/health/pneumonia"
IMAGE_SUMMARY = re.compile(r"\b(?:my|this|the) (?:chest )?(?:x ray|image|scan|radiograph)\b")
SAFETY_TERMS = {"dose", "dosage", "cure", "treat", "treatment", "interactions", "interaction",
                "diagnose", "diagnosis", "urgent", "severity", "severe", "safe", "cause", "caused"}


def _normalized(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _definition(question):
    match = DEFINITION.fullmatch(_normalized(question))
    if not match:
        return None
    term = next(value for value in match.groups() if value)
    key = next((key for key, aliases in FINDING_NAMES.items() if term in aliases), None)
    corrected = key is None
    # Only correct close, unambiguous spellings of a single term in a definition request.
    if corrected and term.isalpha() and len(term) >= 8:
        ranked = sorted(
            (SequenceMatcher(None, term, key, autojunk=False).ratio(), key)
            for key in FINDING_NAMES if key.isalpha() and abs(len(key) - len(term)) <= 3
        )
        if ranked and ranked[-1][0] >= 0.84 and (len(ranked) == 1 or ranked[-1][0] - ranked[-2][0] >= 0.10):
            key = ranked[-1][1]
    if key is None:
        return None
    name, meaning, _ = CONCEPTS[key]
    answer = f"{name} means {meaning}."
    if corrected:
        answer = f"Did you mean {name.lower()}? {answer}"
    answer += f'\n\nFor this visit’s result, ask “What did the model say about {name.lower()}?”'
    sources = []
    if key == "cardiomegaly":
        sources = [CARDIOMEGALY_SOURCE]
        answer += f"\n\nSource: Mayo Clinic · {sources[0]}"
    if key == "pneumonia":
        sources = [PNEUMONIA_SOURCE]
        answer = ("Pneumonia is a lung infection. The small air sacs in one or both lungs can fill with "
                  "fluid or pus, which can make breathing harder.\n\n"
                  "For this visit’s result, ask “What did the model say about pneumonia?”"
                  f"\n\nSource: NHLBI, NIH · {sources[0]}")
    return answer, sources


def init_search():
    with closing(open_db()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS visit_search (
            session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
            chunk_id TEXT NOT NULL, source TEXT NOT NULL, document TEXT NOT NULL,
            PRIMARY KEY (session_id, chunk_id)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS visit_search_versions (
            session_id TEXT PRIMARY KEY REFERENCES sessions(session_id) ON DELETE CASCADE,
            version_no INTEGER NOT NULL
        )""")


def replace_report(db, session_id, version_no, entries):
    removed = db.execute(
        "DELETE FROM visit_search WHERE session_id = ? AND source IN (?, ?)",
        (session_id, *REPORT_SOURCES),
    ).rowcount
    db.executemany("INSERT INTO visit_search VALUES (?, ?, ?, ?)",
                   ((session_id, key, meta["source"], doc) for key, doc, meta in entries))
    db.execute("""INSERT INTO visit_search_versions VALUES (?, ?)
        ON CONFLICT(session_id) DO UPDATE SET version_no = excluded.version_no""", (session_id, version_no))
    return removed


def index_session_data(session_id, doctor_report, xray_findings, prescribed_medicines, symptoms):
    docs = [("doctor_report", s) for s in report_chunks(doctor_report)]
    docs.extend(("xray_finding", f"{key}: {value}") for key, value in xray_findings.items())
    docs.extend(("medicine", str(name)[:200]) for name in prescribed_medicines)
    if symptoms.strip():
        docs.append(("symptoms", symptoms.strip()))
    with closing(open_db()) as db, db:
        db.executemany("INSERT INTO visit_search VALUES (?, ?, ?, ?)",
                       ((session_id, f"initial_{i}", source, text) for i, (source, text) in enumerate(docs)))
    return len(docs)


def _trend(db, session_id):
    visits = db.execute("""SELECT s.created_at, v.report_text, v.structured_findings
        FROM sessions s JOIN report_versions v ON v.session_id = s.session_id AND v.is_final = 1
        WHERE s.patient_id = (SELECT patient_id FROM sessions WHERE session_id = ?)
        ORDER BY s.created_at DESC LIMIT 2""", (session_id,)).fetchall()
    if len(visits) < 2:
        return "At least two saved image visits in this record are needed for a comparison.", []
    latest, earlier = [set(json.loads(row["structured_findings"]).get("findings", {})) for row in visits]
    added = ", ".join(label.replace("_", " ") for label in sorted(latest - earlier))
    removed = ", ".join(label.replace("_", " ") for label in sorted(earlier - latest))
    changes = "\n".join(filter(None, [
        f"Listed only in the later report: {added}." if added else "",
        f"Listed only in the earlier report: {removed}." if removed else "",
    ])) or "The same finding names are listed in both reports."
    excerpts = "\n\n".join(
        f"{row['created_at'][:16].replace('T', ' ')} UTC\n{row['report_text'][:1500]}"
        for row in reversed(visits)
    )
    return f"Saved report comparison\n\n{changes}\n\n{excerpts}", [row["report_text"] for row in visits]


def _medicine_reference(name):
    normalized = re.sub(r"\s+\d+(?:\.\d+)?\s*(?:mg|mcg|g)$", "", name.strip().lower())
    return next((item for item in MEDICINES.values() if normalized in item["aliases"]), None)


def _current_visit(db, session_id):
    final = db.execute("""SELECT v.version_no, v.source, v.report_text, v.structured_findings,
                                  i.version_no AS indexed_version
        FROM report_versions v LEFT JOIN visit_search_versions i ON v.session_id = i.session_id
        WHERE v.session_id = ? AND v.is_final = 1""", (session_id,)).fetchone()
    rows = db.execute(
        "SELECT source, document FROM visit_search WHERE session_id = ? ORDER BY chunk_id",
        (session_id,),
    ).fetchall()
    if final is None:
        return None, {}, rows
    structured = json.loads(final["structured_findings"] or "{}")
    if final["version_no"] == final["indexed_version"]:
        return final, structured, rows
    # Retrieve immediately from the current immutable version when indexing is delayed.
    rows = [row for row in rows if row["source"] not in REPORT_SOURCES]
    _, docs, metas = build_chunks(session_id, final["version_no"], final["report_text"], structured)
    rows.extend({"source": meta["source"], "document": doc} for doc, meta in zip(docs, metas))
    return final, structured, rows


def _named_findings(text):
    normalized = f" {_normalized(text)} "
    return [key for key, aliases in FINDING_NAMES.items() if any(f" {alias} " in normalized for alias in aliases)]


def _history_focus(db, session_id):
    last = db.execute("""SELECT question FROM turns WHERE session_id = ? AND classification != 'OFF_TOPIC'
                         ORDER BY turn_id DESC LIMIT 1""", (session_id,)).fetchone()
    return _named_findings(last["question"]) if last else []


def _origin(final, structured):
    if final is None:
        return "Information saved for this visit"
    if final["source"] == "doctor_edit":
        status = "Doctor-approved" if structured.get("review_approved") else "Doctor-reviewed"
        return f"{status} report · version {final['version_no']}"
    return "Preliminary AI analysis"


def _model_finding(row):
    name, status = row["name"], row["status"]
    return {
        "present": f"The model flagged {name.lower()} for review.",
        "possible": f"The model was uncertain about {name.lower()}.",
        "not_detected": f"{name} scored below the model’s reporting threshold for this image.",
        "not_assessed": f"The model has limited support for assessing {name.lower()} on this image.",
    }.get(status, f"{name} has no saved reporting status.")


def _summary(model_rows):
    flagged = [row["name"] for row in model_rows if row["status"] == "present"]
    uncertain = [row["name"] for row in model_rows if row["status"] == "possible"]
    limited = sum(row["status"] == "not_assessed" for row in model_rows)
    summary = "Findings flagged for review: " + (", ".join(flagged) if flagged else "none") + "."
    if uncertain:
        summary += " Uncertain findings: " + ", ".join(uncertain) + "."
    if limited:
        summary += f" The model had limited support for {limited} of the findings it evaluated."
    return summary + " These are preliminary results for clinician review."


def _report_rows(records, words):
    docs = [r["document"] for r in records if r["source"] == "doctor_report"]
    if "report" in words:
        docs.sort(key=lambda text: not text.startswith(("SUPPLIED REPORT", "DOCTOR'S NOTE")))
    return docs


def _finding_evidence(records, named):
    docs = [r["document"] for r in records if r["source"] in REPORT_SOURCES and
            any(key in _named_findings(r["document"]) for key in named)]
    # A focused finding line is more useful than a dense overview that also happens to mention it.
    return sorted(docs, key=lambda text: (not text.startswith(("X-ray finding", "The reviewing doctor")), len(text)))


def _visit_answer(question, words, named, final, structured, records, detailed, generation=True):
    origin = _origin(final, structured)
    limit = 5 if detailed else 3
    model_rows = (structured.get("model_findings") or []) if final and final["source"] != "doctor_edit" else []
    if named:
        rows = [r for r in model_rows if r["id"] in named]
        evidence = _finding_evidence(records, named)[:limit]
        if rows:
            if not evidence:
                evidence = [_model_finding(row) for row in rows]
            return origin + "\n\n" + " ".join(map(_model_finding, rows)), evidence, "stored_finding"
        if evidence:
            return origin + "\n\n" + "\n\n".join(evidence), evidence, "report_excerpt"
        names = ", ".join(CONCEPTS[key][0].lower() for key in named)
        return f"The current visit has no saved finding for {names}.", [], "no_evidence"

    image_summary = IMAGE_SUMMARY.search(_normalized(question)) and words.intersection({"say", "show", "read", "explain", "summary", "findings", "results"})
    if image_summary or words & {"summary", "summarize", "report", "findings", "results", "impression"}:
        evidence = _report_rows(records, words)[:limit]
        if model_rows and "report" not in words:
            return origin + "\n\n" + _summary(model_rows), evidence, "stored_summary"
        if evidence:
            return origin + "\n\n" + "\n\n".join(evidence), evidence, "report_excerpt"

    candidates = list(dict.fromkeys(row["document"] for row in records))[:64]
    passages, retrieval_mode = retrieve(question, candidates)
    if not passages:
        return "This visit has no saved evidence for that question. Try asking about the current report or a specific finding.", [], "no_evidence"
    evidence, generated = select_evidence(question, passages, limit) if generation else (passages[:limit], False)
    if not evidence:
        return "I found related text but no excerpt that directly answers your question.", [], retrieval_mode
    method = f"{retrieval_mode}_model_selected" if generated else retrieval_mode
    return origin + "\n\n" + "\n\n".join(evidence), evidence, method


def _medicine_answer(words, records):
    medicines = [r["document"] for r in records if r["source"] == "medicine"]
    named = [name for name in medicines if (reference := _medicine_reference(name)) and words.intersection(reference["aliases"])]
    if not named and not words & {"medication", "medications", "medicine", "medicines", "prescription"}:
        return None
    evidence = []
    for name in named or medicines:
        ref = _medicine_reference(name)
        evidence.append(f'{name}: {ref["purpose"]} Source: {ref["url"]}' if ref
                        else f"{name}: no general reference available.")
    return "\n\n".join(evidence) if evidence else "No medicines were entered for this visit.", evidence


def answer_question(session_id, question):
    definition = _definition(question)
    if definition:
        answer, sources = definition
        log_turn(session_id, question, "GENERAL_MEDICAL", answer)
        return {"answer": answer, "classification": "GENERAL_MEDICAL", "retrieved_session_chunks": [],
                "retrieved_kb_chunks": sources, "confidence": None, "insufficient_session_data": False,
                "answer_method": "medical_reference"}

    words = set(re.findall(r"[^\W_]+", question.casefold()))
    named = _named_findings(question)
    detailed = get_explanation_level(session_id) == "detailed"
    version = None
    with closing(open_db()) as db:
        db.execute("BEGIN")
        if words & {"trend", "compare", "previous", "changed", "change", "visits"}:
            classification, method = "TREND_COMPARISON", "visit_comparison"
            answer, evidence = _trend(db, session_id)
        else:
            classification = "SESSION_GROUNDED"
            if words & SAFETY_TERMS:
                answer = "A clinician can use the complete medical context to assess diagnosis, urgency, medication safety or treatment."
                evidence, method = [], "clinical_scope"
            else:
                follow_up = words & {"it", "that", "those"} and words & {"what", "where", "which", "explain", "mean"}
                if not named and follow_up:
                    named = _history_focus(db, session_id)
                final, structured, records = _current_visit(db, session_id)
                version = final["version_no"] if final else None
    if classification == "SESSION_GROUNDED" and not words & SAFETY_TERMS:
        medicine = _medicine_answer(words, records)
        if medicine:
            answer, evidence = medicine
            method = "entered_medicines"
        elif not named and DEFINITION.fullmatch(_normalized(question)):
            answer, evidence, method = "I do not have a verified definition for that term in the chest X-ray reference.", [], "no_reference"
        else:
            answer, evidence, method = _visit_answer(question, words, named, final, structured, records, detailed)
            with closing(open_db()) as db:
                db.execute("BEGIN")
                current = db.execute("SELECT version_no FROM report_versions WHERE session_id = ? AND is_final = 1",
                                     (session_id,)).fetchone()
                if (current["version_no"] if current else None) != version:
                    final, structured, records = _current_visit(db, session_id)
                    version = final["version_no"] if final else None
                    answer, evidence, method = _visit_answer(question, words, named, final, structured, records,
                                                               detailed, generation=False)
    log_turn(session_id, question, classification, answer)
    return {"answer": answer, "classification": classification, "retrieved_session_chunks": evidence,
            "confidence": None, "insufficient_session_data": not evidence, "answer_method": method,
            "report_version": version}
