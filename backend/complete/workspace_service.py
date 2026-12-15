"""Private Module 4 process for the full account workspace."""

import os
import secrets

from fastapi import Request
from fastapi.responses import JSONResponse

from module4_api import app
from review_access import router as review_router

TOKEN = os.environ["MEDLUMINA_PRIVATE_TOKEN"]
if len(TOKEN) < 32 or os.getenv("MEDLUMINA_FULL_RAG") != "1":
    raise RuntimeError("Configure the private full-workspace launcher.")

app.include_router(review_router)


@app.middleware("http")
async def authorize_workspace_proxy(request: Request, call_next):
    authorization = request.headers.get("authorization", "").encode()
    if not secrets.compare_digest(authorization, f"Bearer {TOKEN}".encode()):
        return JSONResponse({"detail": "Unauthorized."}, status_code=401)
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response
