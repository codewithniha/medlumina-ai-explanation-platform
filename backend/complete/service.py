"""Isolated application combining the live model and the existing account/visit API."""
from contextlib import asynccontextmanager, closing
import os
import secrets

from fastapi import Request
from fastapi.responses import JSONResponse

from backend.live import service as live
from accounts_schema import init_accounts_schema
import auth_core
from dicom_store import init_dicom_schema
from module4_api import app as workspace, ensure_kb_indexed
from private_rag import local_answer_service
from review_access import init_review_grants, router as review_router

app = live.app
app.state.complete_workspace = True
if os.getenv("MEDLUMINA_LOCAL_QA") != "1":
    raise RuntimeError("The isolated demo requires local QA. Approve a separate service before enabling external providers.")
for variable in ("SESSION_DB_PATH", "PRIVATE_STORE_DIR", "MEDLUMINA_DATA_KEY"):
    if not os.getenv(variable):
        raise RuntimeError(f"Set an isolated {variable} before startup.")

original_lifespan = app.router.lifespan_context


@asynccontextmanager
async def lifespan(application):
    init_accounts_schema()
    init_dicom_schema()
    init_review_grants()
    ensure_kb_indexed()
    with local_answer_service():
        async with original_lifespan(application):
            workspace.state.live_service = application.state.service
            yield


app.router.lifespan_context = lifespan
workspace.docs_url = None
workspace.openapi_url = None
workspace.include_router(review_router)
app.mount("/workspace", workspace)


@app.middleware("http")
async def model_account(request: Request, call_next):
    if request.url.path.startswith("/workspace/") or request.url.path == "/health":
        return await call_next(request)
    expected = f"Bearer {request.app.state.token}".encode()
    if not secrets.compare_digest(request.headers.get("authorization", "").encode(), expected):
        return JSONResponse({"error": "Unauthorized."}, 401)
    token = request.cookies.get(auth_core.COOKIE_NAME)
    with closing(auth_core.open_db()) as db:
        user = auth_core.get_session_user(db, token)
        if user is not None and user["role"] == "doctor" and not auth_core.doctor_gate(db, user["user_id"])[0]:
            return JSONResponse({"error": "Doctor verification is required."}, 403)
    if user is None:
        return JSONResponse({"error": "Sign in to continue."}, 401)
    if user["role"] not in ("doctor", "patient"):
        return JSONResponse({"error": "This account cannot run image analysis."}, 403)
    if request.method == "POST" and not auth_core.csrf_ok(token, request.headers.get("X-CSRF-Token")):
        return JSONResponse({"error": "CSRF check failed."}, 403)
    request.state.model_owner = user["user_id"]
    return await call_next(request)
