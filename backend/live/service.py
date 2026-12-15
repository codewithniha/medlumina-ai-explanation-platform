"""Serve the locked MIMIC-CXR classifier on the private GPU host."""
import asyncio
import base64
import io
import hashlib
import json
import logging
import math
import os
import re
import secrets
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from threading import Lock
from typing import Literal

import numpy as np
import torch
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from torch.nn import functional as F

from medlumina_mimic.data import DISEASES
from medlumina_mimic.evaluation import deletion_pair
from medlumina_mimic.explain_bundle import CONCEPTS, name_of
from medlumina_mimic.inference import Module2Pipeline
from medlumina_mimic.model import Classifier, image_model, precision, runtime, snapshot
from medlumina_mimic.regions import find_biomarker_regions
from medlumina_mimic.report_parser import extract_disease_mentions
from medlumina_mimic.training import WORKSPACE

LOGGER = logging.getLogger("uvicorn.error")
RUN = WORKSPACE / "medlumina_runs"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 25_000_000
CASE_SECONDS = 30 * 60
MAX_CASES = 16
PREVIEW_SIZE = (512, 512)
FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP")
LIMIT = "Research demo for frontal chest X-rays. A radiologist's review is required. A below-threshold result cannot rule out a finding."
TEXT_LIMIT = 12_000


def png_uri(image):
    with io.BytesIO() as encoded:
        image.save(encoded, "PNG")
        return "data:image/png;base64," + base64.b64encode(encoded.getvalue()).decode("ascii")


def load_image(payload):
    try:
        with Image.open(io.BytesIO(payload), formats=FORMATS) as source:
            if min(source.size) < 64 or source.width * source.height > MAX_PIXELS:
                raise HTTPException(422, "Use an image at least 64 pixels on each side and at most 25 megapixels.")
            if getattr(source, "n_frames", 1) != 1:
                raise HTTPException(422, "Use a single still chest X-ray.")
            image = source.convert("L")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(422, "The image could not be read. Use a valid JPEG, PNG, WebP, GIF or BMP.") from error
    low, high = image.getextrema()
    if low == high:
        raise HTTPException(422, "The image is blank.")
    return image


@dataclass
class Case:
    created: float
    findings: list
    summary: str
    visual: dict
    owner_id: str | None = None
    image_hash: str | None = None


class Service:
    def __init__(self):
        torch.set_num_threads(min(torch.get_num_threads(), 4))
        device = runtime()
        if device.type != "cuda":
            raise RuntimeError("CUDA is required for the live classifier")
        self.model = Classifier(snapshot(), device)
        self.pipeline = Module2Pipeline(self.model, checkpoint=RUN / "fine_tuned.pt",
                                        calibration=RUN / "calibration.json")
        if self.pipeline.method != "fine_tuned":
            raise RuntimeError("The live service requires the selected fine-tuned checkpoint")
        self.model.requires_grad_(False)
        self.prompts = self.model.load_prompts().cpu()
        self.frozen_image = image_model(self.model.directory).to(device)
        self.cases = OrderedDict()
        self.lock = Lock()
        self.performance = self.load_performance()

    def load_performance(self):
        payload = json.loads((RUN / "test_aggregates.json").read_text())
        if payload["classifier_id"] != self.pipeline.classifier_id:
            raise ValueError("Held-out metrics belong to a different checkpoint")
        rows = payload["ablation"]["calibrated_final"]
        if tuple(row["disease"] for row in rows) != DISEASES:
            raise ValueError("Held-out disease ordering differs from the checkpoint")
        metrics = {
            key: mean(row[key] for row in rows if row[key] is not None)
            for key in ("auroc", "auprc", "brier", "coverage")
        }
        return {
            "test_images": rows[0]["images"], "macro_auroc": metrics["auroc"],
            "macro_auprc": metrics["auprc"], "macro_brier": metrics["brier"],
            "coverage": metrics["coverage"], "faithfulness": payload["faithfulness"],
        }

    @contextmanager
    def exclusive(self):
        if not self.lock.acquire(timeout=15):
            raise HTTPException(503, "The model is busy. Try again shortly.")
        try:
            self.expire_cases()
            yield
        finally:
            self.lock.release()

    def expire_cases(self):
        while self.cases and time.monotonic() - next(iter(self.cases.values())).created >= CASE_SECONDS:
            self.cases.popitem(last=False)

    async def expire_idle_cases(self):
        while True:
            await asyncio.sleep(30)
            if self.lock.acquire(blocking=False):
                try:
                    self.expire_cases()
                finally:
                    self.lock.release()

    def case(self, case_id, owner_id=None):
        case = self.cases.get(case_id)
        if case is None or case.owner_id != owner_id:
            raise HTTPException(404, "This analysis expired. Analyze the image again.")
        return case

    @torch.inference_mode()
    def analyze(self, payload, owner_id=None):
        start = time.monotonic()
        with self.exclusive():
            image = load_image(payload)
            _, visual, scores = self.pipeline.analyze(image)
            with precision(self.model.device):
                frozen = self.frozen_image(visual["pixels"])
            embedding = F.normalize(frozen.projected_global_embedding.float(), dim=-1).cpu()
            similarity = torch.einsum("c,dpc->dp", embedding[0], self.prompts).tolist()
            findings = []
            for index, (disease, score) in enumerate(scores.items()):
                record = self.pipeline.calibration.records[disease]
                calibrated = record["validated"]
                if not all(math.isfinite(value) for value in
                           [score["raw_logit"], score["positive_prob"], *similarity[index]]):
                    raise HTTPException(503, "The model returned an invalid result.")
                status = score["status"]
                reason = {
                    "present": "At or above the finding's reporting threshold.",
                    "possible": "Between the finding's thresholds. The model abstained.",
                    "not_detected": "Below the finding's lower threshold.",
                    "not_assessed": (
                        f"Calibration requires at least 20 patients per class. "
                        f"Observed {record['positive_patients']} positive and {record['negative_patients']} negative."
                        if record["reason"] == "insufficient_patient_support" else record["reason"].replace("_", " ")
                    ),
                }[status]
                findings.append({
                    "id": disease, "name": name_of(disease), "status": status, "reason": reason,
                    "raw_logit": float(score["raw_logit"]),
                    "probability": score["positive_prob"] if calibrated else None,
                    "present_threshold": record["present"] if calibrated else None,
                    "possible_threshold": record["possible"] if calibrated else None,
                    "prompt_similarity": {"positive": similarity[index][0], "negative": similarity[index][1]},
                })

            statements = []
            for row in findings:
                if row["status"] in ("present", "possible"):
                    meaning = CONCEPTS[row["id"]][1]
                    phrasing = "flagged a pattern associated with" if row["status"] == "present" else "was uncertain about"
                    statements.append(f"The model {phrasing} {row['name'].lower()} ({meaning}).")
            if not statements:
                statements.append("No supported finding reached the model's reporting or uncertainty thresholds.")
            statements.append(f"{sum(row['status'] == 'not_assessed' for row in findings)} findings were outside the calibrated reporting scope.")
            summary = " ".join(statements)
            preview = visual["padded_image"].resize(PREVIEW_SIZE, Image.Resampling.LANCZOS)
            retained = {
                "padded_image": preview, "pixels": visual["pixels"].cpu(),
                "patches": visual["patches"].cpu(), "global": visual["global"].cpu(),
                "frozen_patches": frozen.projected_patch_embeddings[0].float().cpu(),
            }
            case_id = secrets.token_urlsafe(24)
            self.cases[case_id] = Case(time.monotonic(), findings, summary, retained, owner_id, hashlib.sha256(payload).hexdigest())
            if len(self.cases) > MAX_CASES:
                self.cases.popitem(last=False)
            return {
                "case_id": case_id, "model": "Fine-tuned BioViL-T", "findings": findings,
                "summary": summary, "limitations": LIMIT, "image": png_uri(preview),
                "elapsed_ms": round((time.monotonic() - start) * 1000),
            }

    @torch.inference_mode()
    def explanation(self, query, owner_id=None):
        start = time.monotonic()
        with self.exclusive():
            case = self.case(query.case_id, owner_id)
            if query.finding not in DISEASES:
                raise HTTPException(422, "Unknown finding.")
            finding = case.findings[DISEASES.index(query.finding)]
            if finding["probability"] is None:
                raise HTTPException(422, "This finding has no calibrated explanation for this demo.")
            visual = case.visual
            verification = None
            if query.method == "classifier":
                grid = self.model.contribution(
                    {**visual, "patches": visual["patches"].to(self.model.device)},
                    query.finding, self.pipeline.method,
                )
                if query.polarity == "negative":
                    grid = -grid
                if query.verify and query.polarity == "positive":
                    device_visual = {
                        **visual, "pixels": visual["pixels"].to(self.model.device),
                        "patches": visual["patches"].to(self.model.device),
                    }
                    target, random = deletion_pair(
                        self.model, device_visual, query.finding, self.pipeline.method,
                        torch.Generator().manual_seed(42),
                    )
                    if math.isfinite(target) and math.isfinite(random):
                        verification = {"targeted_logit_drop": target, "random_logit_drop": random}
            else:
                index = DISEASES.index(query.finding)
                prompt = self.prompts[index, int(query.polarity == "negative")]
                grid = torch.einsum("c,chw->hw", prompt, F.normalize(visual["frozen_patches"], dim=0))

            heatmap = np.asarray(self.model.map_to_image(grid, visual["padded_image"]))
            evidence = np.maximum(np.nan_to_num(heatmap, nan=0.0, posinf=0.0, neginf=0.0), 0)
            peak = float(evidence.max())
            if heatmap.shape != PREVIEW_SIZE or peak <= 1e-8:
                return {"overlay": None, "regions": [], "verification": verification,
                        "elapsed_ms": round((time.monotonic() - start) * 1000)}
            weight = evidence / peak
            rgba = np.zeros((*weight.shape, 4), dtype=np.uint8)
            rgba[..., 0] = 255
            rgba[..., 1] = (185 * (1 - weight)).astype(np.uint8)
            rgba[..., 3] = (230 * weight).astype(np.uint8)
            regions = find_biomarker_regions(weight, threshold=0.5)[:3]
            # Region coordinates are in the same 512-pixel square as both images.
            return {"overlay": png_uri(Image.fromarray(rgba)), "regions": regions,
                    "verification": verification, "elapsed_ms": round((time.monotonic() - start) * 1000)}


class ExplainQuery(BaseModel):
    case_id: str = Field(min_length=1, max_length=64)
    finding: str = Field(min_length=1, max_length=64)
    method: Literal["classifier", "phrase"]
    polarity: Literal["positive", "negative"] = "positive"
    verify: bool = False


class Question(BaseModel):
    case_id: str | None = Field(default=None, max_length=64)
    question: str = Field(min_length=1, max_length=500)
    report: str = Field(default="", max_length=TEXT_LIMIT)
    medicines: list[str] = Field(default_factory=list, max_length=30)
    detailed: bool = False


class ReportText(BaseModel):
    report: str = Field(min_length=1, max_length=TEXT_LIMIT)


class CaseReference(BaseModel):
    case_id: str = Field(min_length=1, max_length=64)


def answer(query, case):
    question = query.question.lower().strip()
    if re.search(r"\b(dose|dosage|treat|treatment|prescribe|stop|start|take|cure|medications?|medicines?)\b", question):
        if query.medicines:
            entered = ", ".join(query.medicines)
            return f"Medicines entered: {entered}. A verified medicine reference is unavailable in this demo."
        return "This session cannot answer questions about medicines or treatment."
    if re.search(r"\b(severe|severity|stage|urgent|cause|why|diagnose|diagnosis|normal|safe)\b", question):
        return "The session cannot establish a diagnosis, cause, severity or urgency from these inputs."
    if query.report and re.search(r"\b(report|radiologist|doctor)\b", question):
        return "You supplied the following report text. It is quoted as entered:\n\n" + query.report
    if case:
        matches = [row for row in case.findings
                   if re.search(r"\b" + re.escape(row["id"].replace("_", " ")) + r"\b", question)
                   or re.search(r"\b" + re.escape(row["name"].lower()) + r"\b", question)]
        if matches:
            results = []
            for row in matches:
                sentence = f"{row['name']}: {row['status'].replace('_', ' ')}. {row['reason']}"
                if query.detailed and row["probability"] is not None:
                    sentence += f" Calibrated model probability: {row['probability']:.1%}."
                results.append(sentence)
            return " ".join(results) + " " + LIMIT
        if re.search(r"\b(summary|summarize|results|findings|show)\b", question):
            return case.summary + " " + LIMIT
        if re.search(r"\b(heatmap|overlay|highlight|explanation)\b", question):
            return "The classifier heatmap shows how image areas contributed to a selected model score. It cannot establish the clinical location of a finding."
    return "I can summarize the current image results, explain a listed finding, or quote the report you supplied. I do not have enough grounded information to answer that question."


@asynccontextmanager
async def lifespan(app):
    start = time.monotonic()
    app.state.token = os.environ.get("MEDLUMINA_PRIVATE_TOKEN", "")
    if len(app.state.token) < 32:
        raise RuntimeError("Set MEDLUMINA_PRIVATE_TOKEN to a random secret of at least 32 characters")
    app.state.service = await run_in_threadpool(Service)
    LOGGER.info("MedLumina ready on CUDA in %.2fs", time.monotonic() - start)
    cleanup = asyncio.create_task(app.state.service.expire_idle_cases())
    try:
        yield
    finally:
        cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _error: RequestValidationError):
    return JSONResponse({"error": "Check your input and try again."}, status_code=422)


@app.middleware("http")
async def private_api(request: Request, call_next):
    supplied = request.headers.get("authorization", "").encode()
    expected = f"Bearer {request.app.state.token}".encode()
    if not secrets.compare_digest(supplied, expected):
        return JSONResponse({"error": "Unauthorized."}, status_code=401)
    if request.method == "POST":
        path = request.url.path
        workspace = getattr(request.app.state, "complete_workspace", False)
        if workspace and path.startswith("/workspace/"):
            limit = 64 * 1024 * 1024
        else:
            limit = MAX_IMAGE_BYTES if path in {"/analyze", "/internal/visit-evidence"} else 64 * 1024
        length = request.headers.get("content-length", "")
        if not length.isascii() or not length.isdecimal() or len(length) > 9:
            return JSONResponse({"error": "A valid content length is required."}, status_code=411)
        if int(length) > limit:
            return JSONResponse({"error": "The request is too large."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
def health(request: Request):
    service = request.app.state.service
    return {"ready": True, "device": "cuda", "modeled": len(DISEASES),
            "supported": sum(row["validated"] for row in service.pipeline.calibration.records.values())}


@app.get("/performance")
def performance(request: Request):
    return request.app.state.service.performance


@app.post("/analyze")
async def analyze(request: Request):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Expected chest X-ray image bytes.")
    payload = await request.body()
    if len(payload) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "The image is over 20 MB.")
    return await run_in_threadpool(request.app.state.service.analyze, payload, getattr(request.state, "model_owner", None))


@app.post("/explain")
def explain(query: ExplainQuery, request: Request):
    return request.app.state.service.explanation(query, getattr(request.state, "model_owner", None))


@app.post("/ask")
def ask(query: Question, request: Request):
    service = request.app.state.service
    with service.exclusive():
        case = service.case(query.case_id, getattr(request.state, "model_owner", None)) if query.case_id else None
        return {"answer": answer(query, case)}


@app.post("/summarize-report")
def summarize_report(query: ReportText):
    mentions = extract_disease_mentions(query.report, DISEASES)
    return {"terms": [
        {"name": name_of(disease), "meaning": CONCEPTS[disease][1],
         "excerpt": mention["sentence"], "status": mention["status"]}
        for disease, mention in mentions.items()
    ]}


@app.post("/forget")
def forget(query: CaseReference, request: Request):
    service = request.app.state.service
    with service.exclusive():
        owner = getattr(request.state, "model_owner", None)
        case = service.cases.get(query.case_id)
        if case is not None and case.owner_id == owner:
            service.cases.pop(query.case_id)
    return {"removed": True}
