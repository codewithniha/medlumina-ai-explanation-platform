"""Explicit, revocable access to a single saved visit for a verified doctor."""
import re
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

import auth_core as core
from access_control import require_end_user, session_is_owned
from auth_api import get_db, require_verified_doctor

router = APIRouter(tags=["visit review consent"])
DOCTOR_CODE = re.compile(r"DR-[0-9A-F]{6}")


def init_review_grants():
    with closing(core.open_db()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS visit_review_grants (
            session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
            doctor_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            granted_by TEXT NOT NULL REFERENCES users(user_id),
            granted_at TEXT NOT NULL,
            PRIMARY KEY (session_id, doctor_user_id)
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS review_grants_doctor ON visit_review_grants (doctor_user_id)")


def session_can_review(db, user, session_id):
    if user["role"] != "doctor" or not core.doctor_gate(db, user["user_id"])[0]:
        return False
    if session_is_owned(db, user, session_id):
        return True
    return db.execute("""SELECT 1 FROM visit_review_grants
        WHERE session_id = ? AND doctor_user_id = ?""", (session_id, user["user_id"])).fetchone() is not None


def _owned_saved_visit(db, user, session_id):
    if user["role"] != "patient" or not session_is_owned(db, user, session_id):
        raise HTTPException(404, "Visit not found.")
    if not db.execute("SELECT 1 FROM report_versions WHERE session_id = ? AND is_final = 1",
                      (session_id,)).fetchone():
        raise HTTPException(409, "Save an image analysis before sharing this visit.")


def _grants(db, session_id):
    rows = db.execute("""SELECT u.display_id AS doctor_code, u.full_name, g.granted_at
        FROM visit_review_grants g JOIN users u ON u.user_id = g.doctor_user_id
        WHERE g.session_id = ? ORDER BY g.granted_at DESC""", (session_id,)).fetchall()
    return {"grants": [dict(row) for row in rows]}


class ReviewAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doctor_code: str = Field(min_length=4, max_length=32)
    allow: bool


@router.get("/visits/{session_id}/review-access")
def get_review_access(session_id: str, user=Depends(require_end_user), db=Depends(get_db)):
    _owned_saved_visit(db, user, session_id)
    return _grants(db, session_id)


@router.post("/visits/{session_id}/review-access")
def change_review_access(session_id: str, body: ReviewAccess, user=Depends(require_end_user), db=Depends(get_db)):
    code = body.doctor_code.strip().upper()
    if not DOCTOR_CODE.fullmatch(code):
        raise HTTPException(422, "Enter the doctor’s DR-XXXXXX account code.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        _owned_saved_visit(db, user, session_id)
        doctor = db.execute("SELECT user_id FROM users WHERE display_id = ? AND role = 'doctor'", (code,)).fetchone()
        if body.allow:
            if not doctor or not core.doctor_gate(db, doctor["user_id"])[0]:
                raise HTTPException(404, "Verified doctor code not found.")
            changed = db.execute("""INSERT OR IGNORE INTO visit_review_grants VALUES (?, ?, ?, ?)""",
                                 (session_id, doctor["user_id"], user["user_id"], core._iso(core.utcnow()))).rowcount
        elif doctor:
            changed = db.execute("DELETE FROM visit_review_grants WHERE session_id = ? AND doctor_user_id = ?",
                                 (session_id, doctor["user_id"])).rowcount
        else:
            changed = 0
        if changed:
            core.audit(db, user["user_id"], user["role"],
                       "share_visit" if body.allow else "revoke_visit_share", "session", session_id,
                       after={"doctor_code": code})
        return _grants(db, session_id)


@router.get("/doctor/shared-visits")
def shared_visits(user=Depends(require_verified_doctor), db=Depends(get_db)):
    rows = db.execute("""SELECT s.session_id, s.created_at, p.patient_code, g.granted_at,
        v.version_no, v.source FROM visit_review_grants g
        JOIN sessions s ON s.session_id = g.session_id
        JOIN patients p ON p.patient_id = s.patient_id
        JOIN report_versions v ON v.session_id = s.session_id AND v.is_final = 1
        WHERE g.doctor_user_id = ? ORDER BY g.granted_at DESC""", (user["user_id"],)).fetchall()
    return {"visits": [dict(row) for row in rows]}
