"""Read authoritative Post-hoc evidence from the private model process."""

import base64
import os

import httpx
from fastapi import HTTPException, Request

import auth_core


async def fetch_evidence(request: Request, case_id: str, xray: bytes, entered_report: str):
    session = request.cookies.get(auth_core.COOKIE_NAME, "")
    headers = {
        "Authorization": "Bearer " + os.environ["MEDLUMINA_PRIVATE_TOKEN"],
        "Cookie": f"{auth_core.COOKIE_NAME}={session}",
        "X-CSRF-Token": request.headers.get("X-CSRF-Token", ""),
        "Content-Type": "application/octet-stream",
    }
    try:
        async with httpx.AsyncClient(timeout=65, trust_env=False, follow_redirects=False) as client:
            response = await client.post("http://127.0.0.1:8092/internal/visit-evidence",
                                         params={"case_id": case_id}, headers=headers, content=xray)
    except httpx.RequestError:
        raise HTTPException(503, "The private trained model is unavailable. Please try saving again.") from None
    if response.status_code == 404:
        raise HTTPException(404, "This analysis expired. Analyze the image again.")
    if response.status_code == 422:
        raise HTTPException(422, "The saved image must match the image used for analysis.")
    if response.status_code != 200:
        raise HTTPException(503, "The private model could not prepare this report.")
    data = response.json()
    structured, text = data["structured"], data["text"]
    images = {"xray": xray, **{kind: base64.b64decode(encoded, validate=True)
                             for kind, encoded in data["images"].items()}}
    if entered_report:
        structured["mode"] = "image_and_report"
        structured["entered_report"] = entered_report
        text += "\n\nSUPPLIED REPORT\n" + entered_report
    return structured, text, images
