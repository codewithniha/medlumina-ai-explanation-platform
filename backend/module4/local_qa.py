"""Local retrieval over records, with no outbound model or report transmission."""
import json
import re
from contextlib import closing
from difflib import SequenceMatcher
from pathlib import Path

from auth_core import open_db
from medlumina_mimic.explain_bundle import CONCEPTS
from rag_reindex import build_chunks, report_chunks
from session_store import get_explanation_level, log_turn

REPORT_SOURCES = ("doctor_report", "xray_finding")
MEDICINES = json.loads((Path(__file__).resolve().parents[2] / "lib" / "medicine-references.json").read_text())
STOP = set("a an and are about can did do how i is it me my of on please say should the to what which with you".split())


FINDING_NAMES = {key: {key.replace("_", " "), name.lower()} for key, (name, _, _) in CONCEPTS.items()}
FINDING_NAMES["cardiomegaly"].update({"enlarged heart", "heart enlargement"})
DEFINITION = re.compile(r"(?:what (?:is|are|s) (?:an? )?(.+)|what does (.+) mean|(?:define|meaning of) (.+))")
CARDIOMEGALY_SOURCE = "https://www.mayoclinic.org/diseases-conditions/enlarged-heart/symptoms-causes/syc-20355436"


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
    sources = [CARDIOMEGALY_SOURCE] if key == "cardiomegaly" else []
    if sources:
        answer += f"\n\nSource: Mayo Clinic · {sources[0]}"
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


def _terms(text):
    return set(re.findall(r"\w+", text.lower())) - STOP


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


def _current_sources(db, session_id):
    final = db.execute("""SELECT v.version_no, v.report_text, v.structured_findings, i.version_no AS indexed_version
        FROM report_versions v LEFT JOIN visit_search_versions i ON v.session_id = i.session_id
        WHERE v.session_id = ? AND v.is_final = 1""", (session_id,)).fetchone()
    rows = db.execute(
        "SELECT source, document FROM visit_search WHERE session_id = ? ORDER BY chunk_id",
        (session_id,),
    ).fetchall()
    if final is None or final["version_no"] == final["indexed_version"]:
        return rows
    # Read the current report from the same SQLite snapshot when indexing is delayed or fails.
    rows = [row for row in rows if row["source"] not in REPORT_SOURCES]
    _, docs, metas = build_chunks(
        session_id, final["version_no"], final["report_text"], json.loads(final["structured_findings"]),
    )
    rows.extend({"source": meta["source"], "document": doc} for doc, meta in zip(docs, metas))
    return rows


def answer_question(session_id, question):
    definition = _definition(question)
    if definition:
        answer, sources = definition
        log_turn(session_id, question, "GENERAL_MEDICAL", answer)
        return {"answer": answer, "classification": "GENERAL_MEDICAL", "retrieved_session_chunks": [],
                "retrieved_kb_chunks": sources, "confidence": None, "insufficient_session_data": False}

    words = _terms(question)
    question_text = " " + _normalized(question) + " "
    named_findings = [aliases for aliases in FINDING_NAMES.values()
                      if any(f" {alias} " in question_text for alias in aliases)]
    detailed = get_explanation_level(session_id) == "detailed"
    with closing(open_db()) as db:
        db.execute("BEGIN")
        if words & {"trend", "compare", "previous", "changed", "change", "visits"}:
            classification = "TREND_COMPARISON"
            answer, evidence = _trend(db, session_id)
        else:
            records = _current_sources(db, session_id)
            medicines = [row["document"] for row in records if row["source"] == "medicine"]
            named = [name for name in medicines if (reference := _medicine_reference(name)) and
                     words.intersection(reference["aliases"])]
            if words & {"dose", "dosage", "treat", "treatment", "interactions", "interaction",
                        "diagnose", "diagnosis", "urgent", "severity", "safe", "cause"}:
                answer = "This record cannot establish a diagnosis, urgency, medication safety, or treatment plan."
                evidence = []
            elif named or words & {"medication", "medications", "medicine", "medicines", "prescription"}:
                selected = named or medicines
                evidence = []
                for name in selected:
                    reference = _medicine_reference(name)
                    evidence.append(f'{name}: {reference["purpose"]} Source: {reference["url"]}' if reference
                                    else f"{name}: no general reference available.")
                answer = "\n\n".join(evidence) if evidence else "No medicines were entered for this visit."
            else:
                if named_findings:
                    matches = []
                    for row in records:
                        if row["source"] not in REPORT_SOURCES:
                            continue
                        text = " " + _normalized(row["document"]) + " "
                        if any(f" {alias} " in text for aliases in named_findings for alias in aliases):
                            matches.append(row["document"])
                elif words & {"summary", "summarize", "report", "findings", "results"}:
                    matches = [row["document"] for row in records if row["source"] == "doctor_report"]
                    if "report" in words:
                        matches.sort(key=lambda text: not text.startswith(("SUPPLIED REPORT", "DOCTOR'S NOTE")))
                else:
                    matches = [row["document"] for row in sorted(
                        records, key=lambda r: len(_terms(r["document"]) & words), reverse=True
                    ) if _terms(row["document"]) & words]
                evidence = matches[:5 if detailed else 3]
                answer = "\n\n".join(evidence) if evidence else "This visit has no saved evidence for that question."
            classification = "SESSION_GROUNDED"
    log_turn(session_id, question, classification, answer)
    return {"answer": answer, "classification": classification, "retrieved_session_chunks": evidence,
            "confidence": None, "insufficient_session_data": not evidence}
