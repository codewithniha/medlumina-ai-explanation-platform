"""Local retrieval over records, with no outbound model or report transmission."""
import re
from contextlib import closing

from auth_core import open_db
from rag_reindex import report_chunks
from session_store import get_explanation_level, log_turn

REPORT_SOURCES = ("doctor_report", "xray_finding")
STOP = set("a an and are about can did do how i is it me my of on please say should the to what which with you".split())


def init_search():
    with closing(open_db()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS visit_search (
            session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
            chunk_id TEXT NOT NULL, source TEXT NOT NULL, document TEXT NOT NULL,
            PRIMARY KEY (session_id, chunk_id)
        )""")


def replace_report(db, session_id, entries):
    removed = db.execute(
        "DELETE FROM visit_search WHERE session_id = ? AND source IN (?, ?)",
        (session_id, *REPORT_SOURCES),
    ).rowcount
    db.executemany("INSERT INTO visit_search VALUES (?, ?, ?, ?)",
                   ((session_id, key, meta["source"], doc) for key, doc, meta in entries))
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
    visits = db.execute("""SELECT s.created_at, v.report_text
        FROM sessions s JOIN report_versions v ON v.session_id = s.session_id AND v.is_final = 1
        WHERE s.patient_id = (SELECT patient_id FROM sessions WHERE session_id = ?)
        ORDER BY s.created_at DESC LIMIT 2""", (session_id,)).fetchall()
    if len(visits) < 2:
        return "At least two saved image visits in this record are needed for a comparison.", []
    return "Saved report comparison\n\n" + "\n\n".join(
        f"{row['created_at'][:16].replace('T', ' ')} UTC\n{row['report_text'][:1500]}"
        for row in reversed(visits)
    ), [row["report_text"] for row in visits]


def answer_question(session_id, question):
    words = _terms(question)
    detailed = get_explanation_level(session_id) == "detailed"
    with closing(open_db()) as db:
        if words & {"trend", "compare", "previous", "changed", "change", "visits"}:
            classification = "TREND_COMPARISON"
            answer, evidence = _trend(db, session_id)
        else:
            records = db.execute(
                "SELECT source, document FROM visit_search WHERE session_id = ? ORDER BY chunk_id",
                (session_id,),
            ).fetchall()
            if words & {"dose", "medication", "medications", "medicine", "medicines", "treat", "treatment"}:
                evidence = [row["document"] for row in records if row["source"] == "medicine"]
                answer = ("Medicines entered: " + ", ".join(evidence) + ". " if evidence else "") + \
                    "This record cannot establish a dose or treatment plan."
            elif words & {"diagnose", "diagnosis", "urgent", "severity", "safe", "cause"}:
                answer, evidence = "This record cannot establish a diagnosis, cause, severity, or urgency.", []
            else:
                if words & {"summary", "summarize", "report", "findings", "results"}:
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
