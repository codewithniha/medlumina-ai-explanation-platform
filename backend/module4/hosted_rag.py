"""Gate external processing in the unrestricted account workspace."""

import logging
import os
from urllib.parse import urlsplit

import requests

from llm_client import GEMINI_API_KEY, MEDGEMMA_API_TOKEN, MEDGEMMA_API_URL

LOGGER = logging.getLogger("uvicorn.error")


def verify_hosted_processing() -> bool:
    if os.getenv("MEDLUMINA_APPROVED_HOSTED_PROCESSING") != "1":
        return False
    try:
        endpoint = urlsplit(MEDGEMMA_API_URL)
    except ValueError:
        LOGGER.warning("Hosted Module 4 requires a valid HTTPS MedGemma endpoint.")
        return False
    if (not GEMINI_API_KEY or not MEDGEMMA_API_TOKEN or endpoint.scheme != "https"
            or not endpoint.hostname or endpoint.username or endpoint.password
            or endpoint.query or endpoint.fragment):
        LOGGER.warning("Hosted Module 4 requires approved Gemini credentials and an authenticated HTTPS MedGemma endpoint.")
        return False

    # Demonstrate that the configured endpoint enforces authentication
    # before it can receive any visit context.
    url = f"{MEDGEMMA_API_URL}/generate"
    payload = {"prompt": "Synthetic connectivity check. Reply with the single word READY.", "temperature": 0}
    try:
        challenge = requests.post(url, json=payload, timeout=15, allow_redirects=False)
        if challenge.status_code not in (401, 403):
            LOGGER.warning("Hosted Module 4 is disabled because MedGemma did not reject the unauthenticated probe.")
            return False
        response = requests.post(
            url, headers={"Authorization": f"Bearer {MEDGEMMA_API_TOKEN}"},
            json=payload, timeout=35, allow_redirects=False,
        )
        response.raise_for_status()
        text = response.json().get("text")
        if response.status_code != 200 or not isinstance(text, str) or not text.strip():
            LOGGER.warning("Authenticated MedGemma did not return a usable generation response.")
            return False
        return True
    except (requests.RequestException, ValueError, AttributeError) as error:
        LOGGER.warning("Hosted Module 4 verification failed (%s).", type(error).__name__)
        return False
