"""
test_access.py  --  Step 3b tests: the REAL module4_api.py routes with the
guards, on a THROWAWAY database (never your real sessions.db).

HONEST SCOPE: the AI parts (Gemini / MedGemma / Chroma indexing / the answer
pipeline / OCR) are replaced by tiny fakes so this test needs no API keys, no
GPU and no internet. What is real: module4_api.py's routes, the login/CSRF/doctor
guards, the ownership checks and the SQLite database. What is NOT tested here:
the AI answers themselves (unchanged by step 3b).

Run from backend/module4:   python test_access.py
Most tests try something FORBIDDEN and expect a refusal.
"""

import os
import sqlite3
import sys
import tempfile
import types
from datetime import date, timedelta

_fd, TMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["SESSION_DB_PATH"] = TMP_DB
os.environ["COOKIE_SECURE"] = "false"

CALLS = {"index": [], "answer": [], "transcribe": 0}


def _fake(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod


def _fake_index(**kw):
    CALLS["index"].append(kw)
    return 3


def _fake_answer(session_id, question):
    CALLS["answer"].append((session_id, question))
    return {"classification": "SESSION_GROUNDED", "answer": "fake answer"}


def _fake_transcribe(*a, **k):
    CALLS["transcribe"] += 1
    return "fake report text"


_fake("llm_client", MEDGEMMA_API_URL="")
_fake("ocr", transcribe_handwritten_report=_fake_transcribe, transcribe_report_from_pdf=_fake_transcribe)
_fake("kb_indexer", ensure_kb_indexed=lambda: None)
_fake("session_indexer", index_session_data=_fake_index)
_fake("module4_pipeline", answer_question=_fake_answer)

from fastapi.testclient import TestClient  # noqa: E402

import admin_ops  # noqa: E402
import auth_api  # noqa: E402
import auth_core as core  # noqa: E402
import module4_api  # noqa: E402  (the real file under test)

app = module4_api.app
PW = "correct-horse-battery"
passed = failed = 0


def check(label, condition):
    global passed, failed
    print(f"  [{'PASS' if condition else 'FAIL'}] {label}")
    if condition:
        passed += 1
    else:
        failed += 1


def sql(query, params=()):
    conn = sqlite3.connect(TMP_DB)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(query, params)
        conn.commit()
        return cur.fetchall()
    finally:
        conn.close()


def future(days=365):
    return (core.utcnow().date() + timedelta(days=days)).isoformat()


def past(days=1):
    return (core.utcnow().date() - timedelta(days=days)).isoformat()


class Person:
    """A client (browser) plus its CSRF header."""

    def __init__(self, client, csrf, user_id):
        self.c, self.h, self.user_id = client, {"X-CSRF-Token": csrf}, user_id

    def post(self, path, json=None, **kw):
        return self.c.post(path, json=json, headers=self.h, **kw)

    def post_nocsrf(self, path, json=None):
        return self.c.post(path, json=json)

    def get(self, path):
        return self.c.get(path)


def new_patient(email):
    c = TestClient(app)
    r = c.post("/auth/register/patient", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    return Person(c, r.json()["csrf_token"], r.json()["user"]["user_id"])


def new_legacy_doctor(email, pmdc):
    """An account created BEFORE PMDC checks were dropped (the sign-up route no longer exists)."""
    conn = core.open_db()
    try:
        core.create_doctor_user(conn, email, PW, "Dr Test Person", "Test Father", pmdc)
    finally:
        conn.close()
    c = TestClient(app)
    r = c.post("/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return Person(c, r.json()["csrf_token"], r.json()["user"]["user_id"])


def new_admin(email):
    conn = core.open_db()
    try:
        core.create_admin_user(conn, email, PW, "Admin Person")
    finally:
        conn.close()
    c = TestClient(app)
    r = c.post("/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return Person(c, r.json()["csrf_token"], r.json()["user"]["user_id"])


START = {"doctor_report": "Mild right lower zone opacity.", "xray_findings": {"pneumonia": 0.8}}


def run():
    auth_api.login_limiter = core.RateLimiter(10_000, 600)
    auth_api.register_limiter = core.RateLimiter(10_000, 3600)

    with TestClient(app) as boot:   # runs the real startup (lifespan) once
        print("\n[TEST 1] Startup wiring")
        tables = {r["name"] for r in sql("SELECT name FROM sqlite_master WHERE type='table'")}
        check("startup created the account tables (init_accounts_schema is wired in)",
              {"users", "doctor_profiles", "auth_sessions", "audit_log"} <= tables)
        check("/health stays public", boot.get("/health").status_code == 200)

        alice = new_patient("alice@example.com")
        bob = new_patient("bob@example.com")
        admin = new_admin("admin@example.com")

        print("\n[TEST 2] Not logged in -> 401 on every Module 4 route")
        anon = TestClient(app)
        for method, path, body in [
            ("get", "/records", None),
            ("post", "/patient/lookup", {"patient_code": "PT-AAAAAA"}),
            ("post", "/session/start", START),
            ("post", "/session/ask", {"session_id": "x", "question": "hi"}),
            ("post", "/session/history", {"session_id": "x"}),
            ("post", "/session/explanation_level", {"session_id": "x", "explanation_level": "simple"}),
            ("get", "/admin/doctors", None),
        ]:
            r = getattr(anon, method)(path, **({"json": body} if body is not None else {}))
            check(f"{method.upper()} {path}", r.status_code == 401)
        r = anon.post("/report/transcribe", files={"image": ("r.png", b"x", "image/png")})
        check("POST /report/transcribe", r.status_code == 401)
        check("no AI work was triggered by any of those", not CALLS["index"] and not CALLS["answer"]
              and CALLS["transcribe"] == 0)

        print("\n[TEST 3] A patient starts a visit; the new record belongs to them")
        r = alice.post("/session/start", START)
        check("alice /session/start -> 200", r.status_code == 200)
        a_sid, a_code = r.json()["session_id"], r.json()["patient_code"]
        owner = sql("SELECT owner_user_id FROM patients WHERE patient_code = ?", (a_code,))[0]["owner_user_id"]
        check("record is owned by alice", owner == alice.user_id)
        r = alice.post("/session/start", {**START, "patient_code": a_code})
        check("second visit under her own code -> 200", r.status_code == 200)
        check("... and it joined the SAME record", r.json()["patient_id"] == sql(
            "SELECT patient_id FROM patients WHERE patient_code = ?", (a_code,))[0]["patient_id"])
        recs = alice.get("/records").json()["records"]
        check("GET /records lists her record with 2 visits", len(recs) == 1 and recs[0]["visit_count"] == 2
              and recs[0]["patient_code"] == a_code)
        r = alice.post("/session/start", {**START, "owner_user_id": bob.user_id})
        check("a body that tries to set owner_user_id is ignored (record still hers)",
              r.status_code == 200 and sql("SELECT owner_user_id FROM patients WHERE patient_code = ?",
                                           (r.json()["patient_code"],))[0]["owner_user_id"] == alice.user_id)

        print("\n[TEST 4] Her own visit works for her")
        check("ask -> 200", alice.post("/session/ask", {"session_id": a_sid, "question": "What is this?"}).status_code == 200)
        check("history -> 200", alice.post("/session/history", {"session_id": a_sid}).status_code == 200)
        check("change level -> 200", alice.post("/session/explanation_level",
                                                {"session_id": a_sid, "explanation_level": "detailed"}).status_code == 200)
        check("lookup own code -> 200", alice.post("/patient/lookup", {"patient_code": a_code}).status_code == 200)

        print("\n[TEST 5] Bob cannot touch alice's record or visit (looks like 'does not exist')")
        n_sessions = len(sql("SELECT 1 FROM sessions"))
        n_index, n_answer = len(CALLS["index"]), len(CALLS["answer"])
        r1 = bob.post("/session/start", {**START, "patient_code": a_code})
        check("start a visit in alice's record -> 404", r1.status_code == 404)
        check("... no session was created and nothing indexed",
              len(sql("SELECT 1 FROM sessions")) == n_sessions and len(CALLS["index"]) == n_index)
        r2 = bob.post("/patient/lookup", {"patient_code": a_code})
        check("lookup alice's code -> 404", r2.status_code == 404)
        r_unknown = bob.post("/patient/lookup", {"patient_code": "PT-ZZZZZZ"})
        check("... same wording as a code that truly does not exist",
              r2.json()["detail"].replace(a_code, "X") == r_unknown.json()["detail"].replace("PT-ZZZZZZ", "X"))
        r3 = bob.post("/session/ask", {"session_id": a_sid, "question": "show me her report"})
        check("ask on alice's session -> 404", r3.status_code == 404)
        check("... the AI pipeline was never called", len(CALLS["answer"]) == n_answer)
        r_missing = bob.post("/session/ask", {"session_id": "no-such-session", "question": "hi"})
        check("... same wording as a session that truly does not exist", r3.json() == r_missing.json())
        check("history of alice's session -> 404", bob.post("/session/history", {"session_id": a_sid}).status_code == 404)
        before = sql("SELECT explanation_level FROM sessions WHERE session_id = ?", (a_sid,))[0][0]
        check("change alice's explanation level -> 404", bob.post(
            "/session/explanation_level", {"session_id": a_sid, "explanation_level": "simple"}).status_code == 404)
        check("... and it did not change", sql("SELECT explanation_level FROM sessions WHERE session_id = ?",
                                               (a_sid,))[0][0] == before)
        check("bob's /records is empty", bob.get("/records").json()["records"] == [])

        print("\n[TEST 6] Old records from before accounts existed are not open to anyone")
        sql("INSERT INTO patients (patient_id, patient_code, name, created_at) VALUES ('legacy-p', 'PT-OLD111', 'Old', '2026-01-01')")
        sql("INSERT INTO sessions (session_id, created_at, patient_id) VALUES ('legacy-s', '2026-01-01', 'legacy-p')")
        check("alice lookup of unowned record -> 404", alice.post("/patient/lookup", {"patient_code": "PT-OLD111"}).status_code == 404)
        check("alice start in unowned record -> 404", alice.post("/session/start", {**START, "patient_code": "PT-OLD111"}).status_code == 404)
        check("alice ask on unowned visit -> 404", alice.post("/session/ask", {"session_id": "legacy-s", "question": "hi"}).status_code == 404)

        print("\n[TEST 7] CSRF protection on the real routes")
        n_answer = len(CALLS["answer"])
        check("ask without CSRF header -> 403", alice.post_nocsrf("/session/ask", {"session_id": a_sid, "question": "hi"}).status_code == 403)
        check("start without CSRF header -> 403", alice.post_nocsrf("/session/start", START).status_code == 403)
        check("... nothing ran", len(CALLS["answer"]) == n_answer)

        print("\n[TEST 8] Admins are not patients: no access to patient features")
        check("admin GET /records -> 403", admin.get("/records").status_code == 403)
        check("admin /session/start -> 403", admin.post("/session/start", START).status_code == 403)

        print("\n[TEST 9] Old doctor accounts work like any other account (no PMDC approval needed)")
        check("the doctor sign-up route is gone", TestClient(app).post("/auth/register/doctor", json={}).status_code in (404, 405))
        doc = new_legacy_doctor("doc@example.com", "12345-P")
        check("legacy doctor GET /records -> 200", doc.get("/records").status_code == 200)
        r = doc.post("/session/start", START)
        check("legacy doctor /session/start -> 200", r.status_code == 200)
        d_sid, d_code = r.json()["session_id"], r.json()["patient_code"]
        check("they own the record they started", sql(
            "SELECT owner_user_id FROM patients WHERE patient_code = ?", (d_code,))[0][0] == doc.user_id)
        r = doc.c.post("/report/transcribe", files={"image": ("r.png", b"x", "image/png")}, headers=doc.h)
        check("legacy doctor /report/transcribe -> 200", r.status_code == 200)
        check("they cannot open alice's visit", doc.post("/session/ask", {"session_id": a_sid, "question": "hi"}).status_code == 404)
        check("alice cannot open their visit", alice.post("/session/ask", {"session_id": d_sid, "question": "hi"}).status_code == 404)
        check("admin still cannot open anyone's visit", admin.post("/session/ask", {"session_id": d_sid, "question": "hi"}).status_code == 403)

        print("\n[TEST 10] Admin routes stay admin-only; disabling an account closes the door at once")
        check("a patient cannot use the admin routes -> 403", alice.get("/admin/doctors").status_code == 403)
        check("an old doctor account cannot use the admin routes -> 403", doc.get("/admin/doctors").status_code == 403)
        check("admin can still open the admin routes -> 200", admin.get("/admin/doctors").status_code == 200)
        sql("UPDATE users SET status = 'disabled' WHERE user_id = ?", (doc.user_id,))
        check("disabled account's very next request -> 401", doc.get("/records").status_code == 401)

        print("\n[TEST 11] Logout really ends access to the data")
        r = alice.post("/auth/logout")
        check("logout -> 200", r.status_code == 200)
        check("alice's old cookie can no longer read her records", alice.get("/records").status_code == 401)

    return failed == 0


if __name__ == "__main__":
    try:
        ok = run()
    finally:
        try:
            os.remove(TMP_DB)
        except OSError:
            pass
    print("\n" + "=" * 60)
    print(f"{passed}/{passed + failed} access tests passed.")
    print("=" * 60)
    sys.exit(0 if ok else 1)
