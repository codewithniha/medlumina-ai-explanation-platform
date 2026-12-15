"""
module4_api.py

FastAPI layer for Module 4. Since step 3b EVERY endpoint except /health
requires a logged-in patient or a PMDC-verified doctor (see auth_api.py,
access_control.py), and a record / visit can only be used by the account that
owns it.

  POST /auth/...        -> register / login / logout / me   (auth_api.py)
  /admin/...            -> approve or reject doctors        (admin_api.py)
  GET  /records         -> the caller's own records (for the "continue or new" picker)
  POST /session/start   -> creates a new visit, indexes report/findings/medicines
  POST /session/ask     -> asks a question within the caller's own visit
  /visits/...           -> save + read back a visit's report and images  (visits_api.py)
  /doctor/...           -> verified-doctor-only review routes            (doctor_api.py)

Run with: uvicorn module4_api:app --reload --port 8001
(port 8001 so it doesn't collide with Module 6's API if both run locally)
"""

from fastapi import Depends, FastAPI, HTTPException, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, JsonValue
from contextlib import asynccontextmanager
from threading import Lock
import os
import requests

LOCAL_QA = os.getenv("MEDLUMINA_LOCAL_QA") == "1"
FULL_RAG = os.getenv("MEDLUMINA_FULL_RAG") == "1"
MEDGEMMA_API_URL = ""
if not LOCAL_QA:
    from llm_client import MEDGEMMA_API_URL
    from ocr import transcribe_handwritten_report, transcribe_report_from_pdf

from accounts_schema import init_accounts_schema
from access_control import claim_new_record, owned_patient_id, require_end_user, session_is_owned
from admin_api import router as admin_router
from auth_api import get_db, router as auth_router
from doctor_api import router as doctor_router
from dicom_api import router as dicom_router
from dicom_store import init_dicom_schema
from visits_api import router as visits_router
from session_store import (
    ReportVersionChanged,
    create_session,
    set_explanation_level,
    VALID_EXPLANATION_LEVELS,
    create_patient,
    get_patient_sessions,
    get_recent_turns,
)
if LOCAL_QA:
    from local_qa import answer_question, index_session_data, init_search as ensure_kb_indexed
else:
    from kb_indexer import ensure_kb_indexed
    from session_indexer import index_session_data
    from module4_pipeline import answer_question

OCR_LOCK = Lock()
RAG_LOCK = Lock()
MAX_REPORT_FILE_BYTES = 20 * 1024 * 1024  # 20MB -- matches lib/api-client.ts


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_accounts_schema()   # no-op once applied; backs up sessions.db before the first migration
    init_dicom_schema()      # table for the encrypted DICOM originals (idempotent)
    ensure_kb_indexed()
    if FULL_RAG:
        from hosted_rag import verify_hosted_processing
        from review_access import init_review_grants
        init_review_grants()
        app.state.full_rag = True
        app.state.hosted_processing = await run_in_threadpool(verify_hosted_processing)
    yield


app = FastAPI(title="MedLumina Module 4 - QA RAG", lifespan=lifespan,
              openapi_url=None if FULL_RAG else "/openapi.json")
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(visits_router)
app.include_router(doctor_router)
app.include_router(dicom_router)

# ── CORS: lets the Next.js frontend actually call this API from a browser ──
# Without this, the browser blocks every request with a CORS error before it
# even reaches your endpoints -- this is NOT a bug in your Python code, it's
# a browser security rule that has to be explicitly opted into on the server
# side. Two origins are allowed: your frontend running locally (what you
# should use for tomorrow's demo -- see chat notes on why) and the deployed
# Vercel URL (for whenever the backend is properly hosted somewhere reachable
# from the internet, not yet true for your laptop + ngrok setup).
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "https://medlumina-ai-explanation-platform-chi.vercel.app",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class StartSessionRequest(BaseModel):
    doctor_report: str = Field(default="", max_length=12000)
    xray_findings: dict[str, JsonValue] = Field(default_factory=dict, max_length=30)
    prescribed_medicines: list[str] = Field(default_factory=list, max_length=30)
    symptoms: str = Field(default="", max_length=1000)
    explanation_level: str = "simple"   # "simple" (default) or "detailed" -- FE-4
    patient_code: str = ""              # optional -- if given, links to that EXISTING patient (from /patient/lookup). Leave blank to create a brand-new patient with a fresh system-generated code.
    patient_name: str = ""              # optional -- only used the FIRST time a new patient is created
    pending_analysis: bool = False


class StartSessionResponse(BaseModel):
    session_id: str
    chunks_indexed: int
    explanation_level: str
    patient_id: str | None = None
    patient_code: str | None = None     # ALWAYS show this to the user if present -- it's the only way they can look up this visit again later


class RecordSummary(BaseModel):
    patient_code: str
    name: str
    created_at: str
    visit_count: int
    last_visit_at: str | None = None


class RecordsResponse(BaseModel):
    records: list[RecordSummary]


class PatientLookupRequest(BaseModel):
    patient_code: str


class PatientSessionSummary(BaseModel):
    session_id: str
    created_at: str
    explanation_level: str


class PatientLookupResponse(BaseModel):
    patient_id: str
    sessions: list[PatientSessionSummary]


class AskRequest(BaseModel):
    session_id: str
    question: str = Field(min_length=1, max_length=500)


class ExplanationLevelRequest(BaseModel):
    session_id: str
    explanation_level: str   # "simple" or "detailed"


class AskResponse(BaseModel):
    classification: str | None
    answer: str
    retrieved_session_chunks: list[str] = []
    retrieved_kb_chunks: list[str] = []
    confidence: float | None = None
    # True when this was a SESSION_GROUNDED answer but the session simply
    # doesn't have enough indexed data yet (0 or 1 chunks -- e.g. only one
    # medicine entered, no symptoms/report/findings) for a real relative
    # confidence comparison. Lets the frontend show an honest explanation
    # instead of a confidence badge silently going missing -- see
    # retriever.py's _hybrid_search docstring for the full reasoning.
    insufficient_session_data: bool = False
    answer_method: str | None = None
    report_version: int | None = None


class SessionHistoryRequest(BaseModel):
    session_id: str


class TurnOut(BaseModel):
    question: str
    classification: str | None
    answer: str
    confidence: float | None = None


class SessionHistoryResponse(BaseModel):
    turns: list[TurnOut]


class TranscribeReportResponse(BaseModel):
    extracted_text: str
    found_text: bool  # False if the image had no readable handwritten text at all


@app.post("/report/transcribe", response_model=TranscribeReportResponse)
async def transcribe_report(request: Request, image: UploadFile = File(...), user: dict = Depends(require_end_user)):
    """
    Accepts a doctor's report -- either a photo (handwritten or printed)
    or a PDF (typed/printed reports commonly come this way from real
    hospitals) -- and returns the transcribed text. Does NOT create a
    session or index anything itself -- the frontend gets the text back,
    shows it to the patient/doctor for review (extraction is never
    perfect, especially on messy handwriting), and only sends it on to
    /session/start once they've confirmed it's accurate. Uses Gemini's
    vision API (cloud) for the image/scanned-page path, not MedGemma --
    doesn't depend on the Colab tunnel being up at all.
    """
    is_image = bool(image.content_type) and image.content_type.startswith("image/")
    is_pdf = image.content_type == "application/pdf"

    if not is_image and not is_pdf:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file must be an image (JPG/PNG/etc.) or a PDF.",
        )

    file_bytes = await image.read(MAX_REPORT_FILE_BYTES + 1)
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # The frontend already blocks files over this size before they're even
    # uploaded (see MAX_REPORT_FILE_BYTES in lib/api-client.ts), but that
    # check can be bypassed by anyone calling this endpoint directly --
    # this is the real enforcement point. Also protects the OCR pipeline
    # itself: a huge scanned PDF means proportionally more Gemini calls
    # (see ocr.py's rate-limit handling), so keeping the input bounded
    # here keeps that bounded too.
    if len(file_bytes) > MAX_REPORT_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File is {len(file_bytes) / (1024 * 1024):.1f}MB, which is over the {MAX_REPORT_FILE_BYTES // (1024 * 1024)}MB limit.",
        )

    if LOCAL_QA or (FULL_RAG and not request.app.state.hosted_processing):
        from local_ocr import transcribe
        if not OCR_LOCK.acquire(blocking=False):
            raise HTTPException(429, "Another report is being read. Try again shortly.")
        try:
            extracted = await run_in_threadpool(transcribe, file_bytes, is_pdf)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except TimeoutError as error:
            raise HTTPException(504, str(error)) from error
        except (RuntimeError, ImportError) as error:
            detail = "Local PDF extraction is unavailable." if isinstance(error, ImportError) else str(error)
            raise HTTPException(503, detail) from error
        finally:
            OCR_LOCK.release()
        return TranscribeReportResponse(extracted_text=extracted, found_text=bool(extracted))
    if not OCR_LOCK.acquire(blocking=False):
        raise HTTPException(429, "Another report is being read. Try again shortly.")
    try:
        if is_pdf:
            extracted_text = await run_in_threadpool(transcribe_report_from_pdf, file_bytes)
        else:
            extracted_text = await run_in_threadpool(transcribe_handwritten_report, file_bytes, image.content_type)
    except ValueError:
        raise HTTPException(422, "The report file could not be read.") from None
    except Exception:
        raise HTTPException(503, "The approved report transcription service is unavailable.") from None
    finally:
        OCR_LOCK.release()

    return TranscribeReportResponse(
        extracted_text=extracted_text,
        found_text=bool(extracted_text),
    )


@app.get("/records", response_model=RecordsResponse)
def my_records(user: dict = Depends(require_end_user), db=Depends(get_db)):
    """
    The caller's OWN records only (a record = one person's whole history, a
    patient_code). Feeds the "continue an existing record / start a new one"
    picker, so nobody has to type a PT-code from memory.
    """
    rows = db.execute(
        """
        SELECT p.patient_code, p.name, p.created_at,
               COUNT(s.session_id) AS visit_count, MAX(s.created_at) AS last_visit_at
        FROM patients p LEFT JOIN sessions s ON s.patient_id = p.patient_id
        WHERE p.owner_user_id = ?
        GROUP BY p.patient_id
        ORDER BY COALESCE(MAX(s.created_at), p.created_at) DESC
        """,
        (user["user_id"],),
    ).fetchall()
    return RecordsResponse(records=[RecordSummary(**dict(r)) for r in rows])


@app.post("/session/start", response_model=StartSessionResponse)
def start_session(req: StartSessionRequest, user: dict = Depends(require_end_user), db=Depends(get_db)):
    # Originally required doctor_report or xray_findings -- but
    # "Prescription / Medicines Only" has always been a real, offered mode
    # in the UI (medicines + optional symptoms, no report or X-ray at
    # all), and this check was silently rejecting that entire mode.
    # Confirmed live: a real medicine + real symptoms got a 400 here with
    # no legitimate way to start a session at all. Any ONE of the three
    # real inputs is enough -- there just needs to be SOMETHING to index
    # and ground answers in.
    xray_findings = {} if FULL_RAG else req.xray_findings
    if not (req.doctor_report or xray_findings or req.prescribed_medicines or req.symptoms
            or (FULL_RAG and req.pending_analysis)):
        raise HTTPException(
            status_code=400,
            detail="Provide at least a doctor_report, xray_findings, prescribed_medicines, or symptoms to start a session.",
        )
    if req.explanation_level not in VALID_EXPLANATION_LEVELS:
        raise HTTPException(
            status_code=400,
            detail=f"explanation_level must be one of {VALID_EXPLANATION_LEVELS}, got '{req.explanation_level}'.",
        )
    # ID system redesign (supervisor feedback): no more phone numbers.
    # - patient_code given -> must be an EXISTING patient (from
    #   /patient/lookup); a wrong/mistyped code is a real error here, not
    #   silently treated as a new patient -- that would be confusing (the
    #   user thinks they're resuming their history, but silently isn't).
    # - patient_code blank -> every new session gets its own real,
    #   system-generated identity automatically. No typing required from
    #   the user; the code is generated here and returned below so the
    #   frontend can show it to them to save for next time.
    # Step 3b: the code must belong to the CALLER. Someone else's code gets
    # exactly the same 404 as a code that does not exist.
    if req.patient_code.strip():
        patient_id = owned_patient_id(db, user, req.patient_code)
        if patient_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"No patient found with code '{req.patient_code}'.",
            )
        patient_code = req.patient_code.strip().upper()
    else:
        patient_id, patient_code = create_patient(name=req.patient_name)
        claim_new_record(db, user, patient_id)   # the new record belongs to the caller

    session_id = create_session(explanation_level=req.explanation_level, patient_id=patient_id)
    n_chunks = index_session_data(
        session_id=session_id,
        doctor_report=req.doctor_report,
        xray_findings=xray_findings,
        prescribed_medicines=req.prescribed_medicines,
        symptoms=req.symptoms,
    )
    return StartSessionResponse(
        session_id=session_id,
        chunks_indexed=n_chunks,
        explanation_level=req.explanation_level,
        patient_id=patient_id,
        patient_code=patient_code,
    )


@app.post("/patient/lookup", response_model=PatientLookupResponse)
def lookup_patient(req: PatientLookupRequest, user: dict = Depends(require_end_user), db=Depends(get_db)):
    """
    Called BEFORE /session/start, when a returning patient/doctor types
    their patient_code into the app. Lets the frontend show "Welcome
    back! You have 3 previous visits" and offer to continue an old session
    (just call /session/ask with that old session_id -- no re-upload
    needed) or start a fresh one under the same identity (call
    /session/start with the same patient_code).

    An unknown code is a real 404 here -- deliberately does NOT silently
    create a new patient under a typo (unlike the old phone-based version).
    """
    patient_id = owned_patient_id(db, user, req.patient_code)   # own records only
    if patient_id is None:
        raise HTTPException(
            status_code=404,
            detail=f"No patient found with code '{req.patient_code}'.",
        )
    sessions = get_patient_sessions(patient_id)
    return PatientLookupResponse(
        patient_id=patient_id,
        sessions=[PatientSessionSummary(**s) for s in sessions],
    )


@app.post("/session/explanation_level")
def update_explanation_level(req: ExplanationLevelRequest, user: dict = Depends(require_end_user),
                             db=Depends(get_db)):
    """
    Lets a patient switch between "simple" and "detailed" mid-conversation
    without starting a new session -- e.g. they start on "simple" and later
    ask for more depth. Not part of the original FE-4 decision (which only
    covered setting it at session start) but a natural, low-cost extension
    of the same field; drop this endpoint if you'd rather keep FE-4 to
    exactly what was scoped.
    """
    if not session_is_owned(db, user, req.session_id):
        raise HTTPException(status_code=404, detail="Session not found. Call /session/start first.")
    if req.explanation_level not in VALID_EXPLANATION_LEVELS:
        raise HTTPException(
            status_code=400,
            detail=f"explanation_level must be one of {VALID_EXPLANATION_LEVELS}, got '{req.explanation_level}'.",
        )
    set_explanation_level(req.session_id, req.explanation_level)
    return {"session_id": req.session_id, "explanation_level": req.explanation_level}


@app.post("/session/ask", response_model=AskResponse)
def ask(req: AskRequest, request: Request, user: dict = Depends(require_end_user), db=Depends(get_db)):
    if not session_is_owned(db, user, req.session_id):
        raise HTTPException(status_code=404, detail="Session not found. Call /session/start first.")
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    version_no = None
    if FULL_RAG:
        if not request.app.state.hosted_processing:
            raise HTTPException(503, "Hosted RAG is disabled until the MedGemma endpoint is authenticated and data processing is approved.")
        from google.api_core.exceptions import GoogleAPICallError
        from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
        from rag_reindex import require_current_index
        if not RAG_LOCK.acquire(blocking=False):
            raise HTTPException(429, "The assistant is answering a question. Please try again shortly.",
                                headers={"Retry-After": "10"})
        try:
            try:
                version_no = require_current_index(db, req.session_id)
            except Exception:
                raise HTTPException(503, "The current report index could not be verified.") from None
            try:
                result = answer_question(req.session_id, req.question, report_version=version_no)
            except ReportVersionChanged:
                raise HTTPException(409, "The report changed while the assistant was answering. Ask again for the corrected report.") from None
            except (GoogleAPICallError, ChatGoogleGenerativeAIError, ConnectionError):
                raise HTTPException(503, "An approved RAG provider is unavailable.") from None
        finally:
            RAG_LOCK.release()
        if result.get("provider_failed"):
            raise HTTPException(503, "MedGemma did not generate an answer. Please try again.")
        current = db.execute("SELECT version_no FROM report_versions WHERE session_id = ? AND is_final = 1",
                             (req.session_id,)).fetchone()
        if (current["version_no"] if current else None) != version_no:
            raise HTTPException(409, "The report changed while the assistant was answering. Ask again for the corrected report.")
    else:
        result = answer_question(req.session_id, req.question)
    return AskResponse(
        classification=result["classification"],
        answer=result["answer"],
        retrieved_session_chunks=result.get("retrieved_session_chunks", []),
        retrieved_kb_chunks=result.get("retrieved_kb_chunks", []),
        confidence=result.get("confidence"),
        insufficient_session_data=result.get("insufficient_session_data", False),
        answer_method="medgemma" if FULL_RAG and "provider_failed" in result else result.get("answer_method"),
        report_version=version_no if FULL_RAG else result.get("report_version"),
    )


@app.post("/session/history", response_model=SessionHistoryResponse)
def session_history(req: SessionHistoryRequest, user: dict = Depends(require_end_user), db=Depends(get_db)):
    """
    Returns every real Q&A turn logged for this session (log_turn() has
    always saved every turn to SQLite -- this endpoint just exposes that
    data, nothing new is being computed here). Used by the frontend to
    restore the chat when the patient navigates away and back, or reopens
    the app later on the same session.
    """
    if not session_is_owned(db, user, req.session_id):
        raise HTTPException(status_code=404, detail="Session not found.")
    turns = get_recent_turns(req.session_id, limit=200)
    return SessionHistoryResponse(turns=[TurnOut(**t) for t in turns])


@app.get("/health")
def health(request: Request):
    """
    Real check, not a hardcoded value -- confirmed live that the frontend's
    "Online" indicator was misleading because this endpoint used to only
    confirm the FastAPI server itself was running, saying nothing about
    whether MedGemma (the actual thing that matters) was reachable. A
    patient could see "Online" while every question failed.

    Short timeout (3s) deliberately -- this endpoint needs to answer fast
    since the frontend may poll it, and a long hang here would make the
    status indicator itself feel broken while waiting to find out MedGemma
    is down.
    """
    medgemma_reachable = False
    hosted = not FULL_RAG or request.app.state.hosted_processing
    if MEDGEMMA_API_URL and hosted:
        try:
            # Any real HTTP response (even a 404, since the Colab server
            # likely only implements POST /generate) proves the tunnel is
            # actually up -- a ConnectionError/Timeout is what proves it
            # isn't. Status code doesn't matter here, reachability does.
            response = requests.get(f"{MEDGEMMA_API_URL}/health", timeout=3, allow_redirects=False)
            medgemma_reachable = response.ok and response.json().get("status") == "ok"
        except (requests.exceptions.RequestException, ValueError, AttributeError):
            medgemma_reachable = False

    return {
        "status": "ok",
        "medgemma_configured": bool(MEDGEMMA_API_URL) and hosted,
        "medgemma_reachable": medgemma_reachable,
        "hosted_processing_approved": request.app.state.hosted_processing if FULL_RAG else None,
    }
