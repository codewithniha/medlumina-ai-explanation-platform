"""Exercise the isolated backend with generated inputs and throwaway accounts."""
import base64
from contextlib import closing
from datetime import timedelta
from io import BytesIO
import os
import secrets

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

import auth_core

BASE = "http://127.0.0.1:8091"
TOKEN = os.environ["MEDLUMINA_PRIVATE_TOKEN"]


class Client:
    def __init__(self, base=BASE, origin=None):
        self.http = httpx.Client(base_url=base, timeout=85, trust_env=False)
        self.origin = origin
        self.csrf = None
        self.cookie = None

    def call(self, method, path, status=200, **kwargs):
        headers = {"Authorization": "Bearer " + TOKEN, **kwargs.pop("headers", {})}
        if self.origin:
            headers["Origin"] = self.origin
        if self.cookie:
            headers["Cookie"] = "ml_session=" + self.cookie
        if self.csrf and method == "POST":
            headers.setdefault("X-CSRF-Token", self.csrf)
        reply = self.http.request(method, path, headers=headers, **kwargs)
        assert reply.status_code == status, (path, reply.status_code, status, reply.text[:160])
        return reply

    def register(self, identity):
        return self.auth("register/patient", identity, 201)

    def auth(self, path, identity, status=200):
        reply = self.call("POST", "/workspace/auth/" + path, status, json=identity)
        self.cookie = reply.cookies.get("ml_session")
        result = reply.json()
        self.csrf = result["csrf_token"]
        assert self.cookie and self.csrf
        return result["user"]


def image():
    im = Image.new("L", (320, 320), 20)
    draw = ImageDraw.Draw(im)
    draw.ellipse((33, 12, 287, 323), fill=140)
    draw.ellipse((52, 53, 154, 253), fill=65)
    draw.ellipse((166, 53, 268, 253), fill=60)
    draw.ellipse((105, 187, 224, 283), fill=160)
    draw.line((160, 28, 162, 273), fill=180, width=9)
    for rib in range(62, 223, 22):
        draw.arc((42, rib, 280, rib+92), 5, 175, 110, 3)
    return im


def png(im):
    out = BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def dicom(im):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    data = FileDataset(None, {}, file_meta=meta, preamble=b"\0"*128)
    data.SOPClassUID = meta.MediaStorageSOPClassUID
    data.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    data.PatientName, data.PatientID = "SYNTHETIC^DEMO", "TEST-ONLY"
    data.StudyInstanceUID, data.SeriesInstanceUID = generate_uid(), generate_uid()
    data.Modality = "DX"
    data.BurnedInAnnotation = "NO"
    data.Rows, data.Columns = im.height, im.width
    data.SamplesPerPixel, data.PhotometricInterpretation = 1, "MONOCHROME2"
    data.BitsAllocated = data.BitsStored = 8
    data.HighBit, data.PixelRepresentation = 7, 0
    data.PixelData = np.array(im, dtype=np.uint8).tobytes()
    out = BytesIO()
    data.save_as(out, enforce_file_format=True)
    return out.getvalue()


def scanned_report(format):
    im = Image.new("L", (1050, 350), "white")
    ImageDraw.Draw(im).text((45, 45), "SYNTHETIC REPORT\nVerification phrase violet lantern.",
                            fill="black", font=ImageFont.load_default(size=48))
    with BytesIO() as out:
        im.save(out, format=format)
        return out.getvalue()


def pdf():
    text = b"BT /F1 16 Tf 40 710 Td (Synthetic report: review marker) Tj ET"
    rows = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(text)).encode() + b" >>\nstream\n" + text + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    bytes_out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, row in enumerate(rows, 1):
        offsets.append(len(bytes_out))
        bytes_out.extend(f"{i} 0 obj\n".encode() + row + b"\nendobj\n")
    xref = len(bytes_out)
    bytes_out.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        bytes_out.extend(f"{offset:010d} 00000 n \n".encode())
    bytes_out.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(bytes_out)


def identity(prefix, nonce):
    return {"email": f"{prefix}-{nonce}@example.invalid", "password": secrets.token_urlsafe(24)}


def analyze(client, pixels):
    output = client.call("POST", "/analyze", content=pixels,
                         headers={"Content-Type": "application/octet-stream"}).json()
    assert output["model"] == "Fine-tuned BioViL-T"
    assert len(output["findings"]) == 13 and sum(r["probability"] is not None for r in output["findings"]) == 5
    return output


def save(client, output, pixels, patient_code="", token=None):
    text = "Synthetic demonstration report."
    visit = client.call("POST", "/workspace/session/start", json={
        "doctor_report": text, "xray_findings": {"model_summary": output["summary"]},
        "prescribed_medicines": [], "patient_code": patient_code,
    }).json()
    import json
    form = {"analysis_json": json.dumps({"case_id": output["case_id"], "report_text": text})}
    if token:
        form["dicom_token"] = token
    saved = client.call("POST", f"/workspace/visits/{visit['session_id']}/analysis", 201,
                         data=form, files={"xray": ("verification.png", pixels, "image/png")}).json()
    return visit, saved


def run():
    n = secrets.token_hex(4)
    basic, stranger, doctor, admin, anonymous = (Client() for _ in range(5))
    basic.register({**identity("patient", n), "full_name": "Synthetic Patient"})
    stranger.register({**identity("other", n), "full_name": "Synthetic Second Patient"})
    admin_cred, doc_cred = identity("admin", n), identity("doctor", n)
    with closing(auth_core.open_db()) as db:
        auth_core.create_admin_user(db, **admin_cred, full_name="Synthetic Admin")
        doctor_user = auth_core.create_doctor_user(db, **doc_cred, full_name="Synthetic Doctor",
                                                  father_name="", pmdc_number="DEMO-" + n.upper())
    admin.auth("login", admin_cred)
    doctor.auth("login", doc_cred)
    ready = anonymous.call("GET", "/health").json()
    assert ready["device"] == "cuda" and ready["modeled"] == 13 and ready["supported"] == 5
    anonymous.call("GET", "/workspace/records", 401)
    anonymous.call("POST", "/analyze", 401, content=b"x", headers={"Content-Type": "application/octet-stream"})
    doctor.call("GET", "/workspace/doctor/visits/00000000-0000-0000-0000-000000000000", 403)
    basic.call("GET", "/workspace/admin/doctors", 403)
    admin.call("GET", "/workspace/admin/doctors?status=pending")
    doctor.call("GET", "/workspace/doctor/shared-visits", 403)
    admin.call("POST", f"/workspace/admin/doctors/{doctor_user['user_id']}/approve",
               json={"checked_on_pmdc_register": True, "license_valid_upto": (auth_core.utcnow().date() + timedelta(days=30)).isoformat()})
    basic.call("POST", "/workspace/session/start", 403, json={}, headers={"X-CSRF-Token": "invalid"})
    print("Account login, anonymous denial, CSRF, pending-doctor restriction and admin approval passed.")

    pixels = png(image())
    output = analyze(basic, pixels)
    case = {"case_id": output["case_id"], "finding": "cardiomegaly", "method": "classifier", "verify": True}
    explanation = basic.call("POST", "/explain", json=case).json()
    assert explanation["overlay"] and explanation["verification"]
    phrase = basic.call("POST", "/explain", json={**case, "method": "phrase"}).json()
    assert phrase["overlay"] and phrase["overlay"] != explanation["overlay"]
    stranger.call("POST", "/explain", 404, json=case)
    assert basic.call("GET", "/performance").json()["test_images"] == 1956
    assert basic.call("POST", "/summarize-report", json={"report": "Mild cardiomegaly."}).json()["terms"]
    visit, _ = save(basic, output, pixels)
    sid = visit["session_id"]
    record = basic.call("GET", "/workspace/records").json()["records"][0]
    assert record["patient_code"] == visit["patient_code"]
    assert len(basic.call("GET", f"/workspace/records/{record['patient_code']}/visits").json()["visits"]) == 1
    page = basic.call("GET", f"/workspace/visits/{sid}").json()
    assert page["report"]["structured"]["model_findings"] == output["findings"]
    assert page["report"]["structured"]["module3_report"]["full_report"]
    assert basic.call("GET", f"/workspace/visits/{sid}/files/xray").content == pixels
    basic.call("GET", f"/workspace/doctor/visits/{sid}", 403)
    doctor.call("GET", f"/workspace/doctor/visits/{sid}", 404)
    stranger.call("GET", f"/workspace/visits/{sid}", 404)
    assert stranger.call("GET", "/workspace/records").json()["records"] == []
    transcript = basic.call("POST", "/workspace/report/transcribe",
                            files={"image": ("synthetic.pdf", pdf(), "application/pdf")}).json()
    assert "review marker" in transcript["extracted_text"]
    for kind, filetype in (("PNG", "image/png"), ("PDF", "application/pdf")):
        transcript = basic.call("POST", "/workspace/report/transcribe", files={
            "image": ("scan." + kind.lower(), scanned_report(kind), filetype),
        }).json()
        assert "violet lantern" in transcript["extracted_text"].lower(), transcript
    basic.call("POST", "/workspace/report/transcribe", 422,
               files={"image": ("damaged.png", b"invalid", "image/png")})
    answer = basic.call("POST", "/workspace/session/ask", json={"session_id": sid, "question": "Show my report"}).json()
    assert "Synthetic demonstration report" in answer["answer"]
    image_reply = basic.call("POST", "/workspace/session/ask", json={
        "session_id": sid, "question": "What does the X-ray show?",
    }).json()
    assert image_reply["answer_method"] == "stored_summary" and image_reply["report_version"] == 1
    assert "Findings flagged for review" in image_reply["answer"]
    pneumonia = basic.call("POST", "/workspace/session/ask", json={
        "session_id": sid, "question": "What is pneumonia?",
    }).json()
    assert pneumonia["classification"] == "GENERAL_MEDICAL" and not pneumonia["retrieved_session_chunks"]
    assert "lung infection" in pneumonia["answer"] and "nhlbi.nih.gov" in pneumonia["answer"]

    for question in ("what is crdiomaegay", "What is an enlarged heart?", "What does cardiomegaly mean?"):
        definition = basic.call("POST", "/workspace/session/ask", json={"session_id": sid, "question": question}).json()
        assert definition["classification"] == "GENERAL_MEDICAL" and not definition["retrieved_session_chunks"]
        assert "the heart is larger than usual" in definition["answer"] and "mayoclinic.org" in definition["answer"]
    unknown = basic.call("POST", "/workspace/session/ask", json={
        "session_id": sid, "question": "What is cardiomyopathy?",
    }).json()
    assert unknown["classification"] != "GENERAL_MEDICAL"
    finding = basic.call("POST", "/workspace/session/ask", json={
        "session_id": sid, "question": "What did the model say about cardiomegaly?",
    }).json()
    assert finding["classification"] == "SESSION_GROUNDED" and finding["retrieved_session_chunks"]
    assert all("cardiomegaly" in chunk.lower() for chunk in finding["retrieved_session_chunks"])
    assert basic.call("POST", "/workspace/session/history", json={"session_id": sid}).json()["turns"]
    second, _ = save(basic, output, pixels, patient_code=record["patient_code"])
    assert second["patient_code"] == record["patient_code"]
    comparison = basic.call("POST", "/workspace/session/ask", json={
        "session_id": second["session_id"], "question": "Compare previous visits",
    }).json()
    assert comparison["classification"] == "TREND_COMPARISON" and len(comparison["retrieved_session_chunks"]) == 2
    basic.call("POST", "/workspace/patient/lookup", json={"patient_code": record["patient_code"]})
    stranger.call("POST", "/workspace/patient/lookup", 404, json={"patient_code": record["patient_code"]})
    print("Actual 13-output CUDA inference, both maps, held-out metrics, patient records, PDF text, local Q&A and visits passed.")
    lexical_visit = basic.call("POST", "/workspace/session/start", json={
        "doctor_report": (
            "The endotracheal tube tip projects three centimeters above the carina.\n\n"
            "The pleural spaces are clear, with no pleural effusion.\n\n"
            "The cardiac silhouette is within normal limits."
        ),
    }).json()["session_id"]
    ask = {"session_id": lexical_visit, "question": "Where is the tip of the breathing tube located?"}
    result = basic.call("POST", "/workspace/session/ask", json=ask).json()
    assert "three centimeters above the carina" in result["answer"], result
    assert any("endotracheal tube" in chunk for chunk in result["retrieved_session_chunks"])
    if os.getenv("MEDLUMINA_TEST_RAG") == "1":
        assert result["answer_method"] == "hybrid_model_selected", result
    stranger.call("POST", "/workspace/session/ask", 404, json=ask)
    unknown = basic.call("POST", "/workspace/session/ask", json={
        "session_id": lexical_visit, "question": "What is the stock price today?",
    }).json()
    assert unknown["answer_method"] in {"no_evidence", "no_reference"} and not unknown["retrieved_session_chunks"]
    print("Natural X-ray question, sourced pneumonia definition, paraphrase retrieval, source selection and record isolation passed.")


    # The patient grants one saved visit to a distinct verified doctor and keeps control of access.
    share = f"/workspace/visits/{sid}/review-access"
    review = f"/workspace/doctor/visits/{sid}"
    doctor_code = doctor_user["display_id"]
    grant = {"doctor_code": doctor_code, "allow": True}
    assert not basic.call("GET", share).json()["grants"]
    basic.call("POST", share, 404, json={"doctor_code": "DR-000000", "allow": True})
    stranger.call("POST", share, 404, json=grant)
    doctor.call("POST", share, 404, json=grant)
    doctor.call("GET", f"/workspace/visits/{sid}/files/xray", 404)
    assert basic.call("POST", share, json=grant).json()["grants"][0]["doctor_code"] == doctor_code
    assert [v["session_id"] for v in doctor.call("GET", "/workspace/doctor/shared-visits").json()["visits"]] == [sid]
    doctor.call("GET", f"/workspace/doctor/visits/{second['session_id']}", 404)
    doctor.call("GET", f"/workspace/records/{record['patient_code']}/visits", 404)
    doctor.call("GET", f"/workspace/visits/{sid}", 404)
    doctor.call("POST", "/workspace/session/ask", 404, json={"session_id": sid, "question": "Show report"})
    assert doctor.call("GET", f"/workspace/visits/{sid}/files/xray").content == pixels
    detail = doctor.call("GET", review).json()
    assert detail["shared"] is True and detail["dicom"] is None
    correction = {
        "base_version_no": 1,
        "decisions": {key: "confirm" for key in detail["report"]["structured"]["findings"]},
        "added": ["Synthetic follow-up marker"],
        "note": "The verified doctor recorded the silver compass correction.",
    }
    result = doctor.call("POST", review + "/edit/findings", json=correction).json()
    assert result["index_ok"] and [x["version_no"] for x in result["versions"]] == [1, 2]
    assert not result["report"]["structured"]["review_approved"]
    result = doctor.call("POST", review + "/edit/findings", json={
        "base_version_no": 2, "approve": True,
        "decisions": {key: "confirm" for key in result["report"]["structured"]["findings"]},
    }).json()
    assert result["index_ok"] and [x["version_no"] for x in result["versions"]] == [1, 2, 3]
    patient_report = basic.call("GET", f"/workspace/visits/{sid}").json()["report"]
    assert patient_report["structured"]["review_approved"] and patient_report["version_no"] == 3
    assert "silver compass" in patient_report["report_text"]
    compared = basic.call("POST", "/workspace/session/ask", json={
        "session_id": second["session_id"], "question": "Compare previous visits",
    }).json()
    assert "Listed only in the earlier report: synthetic follow up marker" in compared["answer"]
    ask = {"session_id": sid, "question": "Show the current report"}
    result = basic.call("POST", "/workspace/session/ask", json=ask).json()
    assert "silver compass" in result["answer"] and "Synthetic demonstration report" not in result["answer"]
    assert result["report_version"] == patient_report["version_no"]
    approved_summary = basic.call("POST", "/workspace/session/ask", json={
        "session_id": sid, "question": "What does the X-ray show?",
    }).json()
    assert approved_summary["report_version"] == patient_report["version_no"]
    assert "Doctor-approved report" in approved_summary["answer"] and "silver compass" in approved_summary["answer"]
    # Model a stale search index with a unique old phrase so retrieval fails if it ignores versioning.
    with closing(auth_core.open_db()) as db, db:
        db.execute("UPDATE visit_search_versions SET version_no = 1 WHERE session_id = ?", (sid,))
        db.execute("INSERT INTO visit_search VALUES (?, 'obsolete_fixture', 'doctor_report', 'Obsolete synthetic archive marker.')", (sid,))
    try:
        result = basic.call("POST", "/workspace/session/ask", json=ask).json()
        assert "silver compass" in result["answer"] and "Obsolete synthetic archive marker" not in result["answer"]
        old = basic.call("POST", "/workspace/session/ask", json={"session_id": sid, "question": "obsolete archive marker"}).json()
        assert not any("Obsolete synthetic archive marker" in text for text in old["retrieved_session_chunks"])
    finally:
        with closing(auth_core.open_db()) as db, db:
            db.execute("DELETE FROM visit_search WHERE session_id = ? AND chunk_id = 'obsolete_fixture'", (sid,))
            db.execute("UPDATE visit_search_versions SET version_no = 3 WHERE session_id = ?", (sid,))
    assert not basic.call("POST", share, json={**grant, "allow": False}).json()["grants"]
    doctor.call("GET", review, 404)
    doctor.call("POST", review + "/edit/findings", 404, json=correction)
    doctor.call("GET", f"/workspace/visits/{sid}/files/xray", 404)
    assert basic.call("GET", f"/workspace/visits/{sid}").json()["report"] == patient_report
    assert not doctor.call("GET", "/workspace/doctor/shared-visits").json()["visits"]
    print("Patient consent, separate verified doctor correction and approval, version-bound Q&A, and access revocation passed.")

    prescription = basic.call("POST", "/workspace/session/start", json={
        "prescribed_medicines": ["Amoxicillin 500 mg", "Synthetic unknown"],
        "symptoms": "Synthetic observation",
    }).json()["session_id"]
    drug_answer = basic.call("POST", "/workspace/session/ask", json={
        "session_id": prescription, "question": "What is amoxicillin?",
    }).json()
    assert "medlineplus.gov" in drug_answer["answer"] and "penicillin-type" in drug_answer["answer"]
    dose = basic.call("POST", "/workspace/session/ask", json={
        "session_id": prescription, "question": "What amoxicillin dose should I take?",
    }).json()
    assert not dose["retrieved_session_chunks"]
    assert basic.call("GET", f"/workspace/visits/{prescription}").json()["medicines"] == ["Amoxicillin 500 mg", "Synthetic unknown"]
    print("Prescription-only record restoration, sourced general medicine information and dose restriction passed.")

    original = dicom(image())
    conversion = doctor.call("POST", "/workspace/dicom/convert",
                             files={"file": ("synthetic.dcm", original, "application/dicom")}).json()
    assert conversion["dicom_token"]
    source = base64.b64decode(conversion["image_base64"])
    doc_output = analyze(doctor, source)
    dvisit, kept = save(doctor, doc_output, source, token=conversion["dicom_token"])
    assert kept["dicom_retained"]
    dsid = dvisit["session_id"]
    review_url = f"/workspace/doctor/visits/{dsid}"
    detail = doctor.call("GET", review_url).json()
    assert detail["report"]["version_no"] == 1 and detail["dicom"] and detail["canvas_px"]
    assert doctor.call("GET", f"/workspace/visits/{dsid}/dicom/original").content == original
    export = doctor.call("GET", f"/workspace/visits/{dsid}/dicom/deidentified").content
    assert b"SYNTHETIC^DEMO" not in export and b"TEST-ONLY" not in export
    assert doctor.call("GET", f"/workspace/visits/{dsid}/dicom/render?center=128&width=256").headers["content-type"] == "image/png"
    basic.call("GET", f"/workspace/visits/{dsid}/dicom/original", 404)
    edited = {
        "base_version_no": 1,
        "decisions": {key: "confirm" for key in detail["report"]["structured"]["findings"]},
        "added": ["Demo review marker"],
        "note": "Synthetic doctor correction included.",
        "regions": {"demo_review_marker": [{"center_xy": [80, 90], "radius_px": 15}]},
    }
    corrected = doctor.call("POST", review_url + "/edit/findings", json=edited).json()
    assert corrected["index_ok"] and corrected["report"]["version_no"] == 2
    assert len(corrected["versions"]) == 2
    doctor.call("POST", review_url + "/edit/findings", 409, json=edited)
    edited_answer = doctor.call("POST", "/workspace/session/ask",
                                json={"session_id": dsid, "question": "Show the final report"}).json()
    assert "Synthetic doctor correction included" in edited_answer["answer"]
    assert "Synthetic demonstration report" not in edited_answer["answer"]
    patient_conversion = basic.call("POST", "/workspace/dicom/convert",
                                    files={"file": ("synthetic.dcm", original, "application/dicom")}).json()
    patient_pixels = base64.b64decode(patient_conversion["image_base64"])
    patient_dicom, _ = save(basic, analyze(basic, patient_pixels), patient_pixels, token=patient_conversion["dicom_token"])
    dicom_sid = patient_dicom["session_id"]
    dicom_share = f"/workspace/visits/{dicom_sid}/review-access"
    basic.call("POST", dicom_share, json=grant)
    assert doctor.call("GET", f"/workspace/doctor/visits/{dicom_sid}").json()["dicom"] is None
    assert doctor.call("GET", f"/workspace/visits/{dicom_sid}/files/xray").content == patient_pixels
    for kind in ("original", "deidentified", "render?center=128&width=256"):
        doctor.call("GET", f"/workspace/visits/{dicom_sid}/dicom/{kind}", 404)

    doctor_id = doctor_user["user_id"]
    with closing(auth_core.open_db()) as db, db:
        db.execute("UPDATE doctor_profiles SET license_valid_upto = '2000-01-01' WHERE user_id = ?", (doctor_id,))
    doctor.call("GET", "/workspace/doctor/shared-visits", 403)
    basic.call("POST", dicom_share, 404, json=grant)
    admin.call("POST", f"/workspace/admin/doctors/{doctor_id}/reject", json={"reason": "Synthetic workflow test"})
    rejected = admin.call("GET", "/workspace/admin/doctors?status=rejected").json()["doctors"]
    assert any(row["user_id"] == doctor_id for row in rejected)
    basic.call("POST", dicom_share, json={**grant, "allow": False})
    print("Shared DICOM exposes only the rendered visit, and licence expiry and rejection remove doctor access.")

    basic.call("POST", "/workspace/auth/logout")
    basic.call("GET", "/workspace/records", 401)
    print("Doctor report review, DICOM retention/download/de-identification/windowing, circle edits, version conflict, re-index and logout passed.")


def run_full_rag():
    import json
    from admin_ops import approve_doctor
    from session_indexer import get_session_collection

    origin = "http://127.0.0.1:3004"
    base = origin + os.environ["NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH"] + "/api"
    patient, doctor = (Client(base, origin) for _ in range(2))
    suffix = secrets.token_hex(5)
    patient.register({"email": f"patient-{suffix}@study.example", "password": secrets.token_urlsafe(24)})
    doctor_login = identity("doctor", suffix)
    with closing(auth_core.open_db()) as db:
        admin = auth_core.create_admin_user(db, **identity("admin", suffix), full_name="Synthetic operator")
        clinician = auth_core.create_doctor_user(db, **doctor_login, full_name="Synthetic reviewer",
                                                father_name="", pmdc_number=f"DEMO-{suffix}")
        approve_doctor(db, admin, clinician["user_id"], auth_core.utcnow().date() + timedelta(days=1))
    doctor.auth("login", doctor_login)

    assert patient.call("GET", "/health").json()["device"] == "cuda"
    dicom_data = dicom(image())
    conversion = patient.call("POST", "/workspace/dicom/convert",
                              files={"file": ("synthetic.dcm", dicom_data, "application/dicom")}).json()
    pixels = base64.b64decode(conversion["image_base64"])
    output = analyze(patient, pixels)
    assert all(np.isfinite(row["raw_logit"]) for row in output["findings"])
    for method in ("classifier", "phrase"):
        explanation = patient.call("POST", "/explain", json={
            "case_id": output["case_id"], "finding": "cardiomegaly", "method": method,
            "verify": method == "classifier",
        }).json()
        assert explanation["overlay"].startswith("data:image/png;base64,")
        if method == "classifier":
            assert np.isfinite(explanation["verification"]["targeted_logit_drop"])
    pending = patient.call("POST", "/workspace/session/start", json={
        "pending_analysis": True, "prescribed_medicines": ["Synthetic entry only"],
        "symptoms": "Synthetic software test.",
    }).json()
    sid = pending["session_id"]
    save_url = f"/workspace/visits/{sid}/analysis"
    form = {"analysis_json": json.dumps({"case_id": output["case_id"], "report_text": "Synthetic supplied note."}),
            "dicom_token": conversion["dicom_token"]}
    patient.call("POST", save_url, 422, data=form,
                 files={"xray": ("wrong.png", png(image()), "image/png")})
    saved = patient.call("POST", save_url, 201, data=form,
                         files={"xray": ("synthetic.png", pixels, "image/png")}).json()
    assert saved["dicom_retained"]
    visit = f"/workspace/visits/{sid}"
    initial = patient.call("GET", visit).json()
    assert initial["report"]["source"] == "ai" and len(initial["report"]["structured"]["model_findings"]) == 13
    assert initial["medicines"] == ["Synthetic entry only"] and initial["symptoms"] == "Synthetic software test."
    assert patient.call("GET", visit + "/dicom/original").content == dicom_data
    assert b"TEST-ONLY" not in patient.call("GET", visit + "/dicom/deidentified").content
    initial_index = get_session_collection(sid).get()
    assert any("Preliminary AI report" in text for text in initial_index["documents"])
    assert any("Synthetic supplied note" in text for text in initial_index["documents"])
    print("PASS CUDA evidence, image binding, DICOM retention and de-identification, and original Chroma indexing.")

    review = f"/workspace/doctor/visits/{sid}"
    doctor.call("GET", review, 404)
    share = visit + "/review-access"
    grant = {"doctor_code": clinician["display_id"], "allow": True}
    patient.call("POST", share, json=grant)
    detail = doctor.call("GET", review).json()
    assert detail["shared"] and detail["dicom"] is None
    doctor.call("GET", visit + "/dicom/original", 404)
    edited = doctor.call("POST", review + "/edit/findings", json={
        "base_version_no": 1,
        "decisions": {name: "confirm" for name in detail["report"]["structured"]["findings"]},
        "note": "Synthetic review marker violet lantern.",
    }).json()
    assert edited["index_ok"] and edited["report"]["version_no"] == 2
    approved = doctor.call("POST", review + "/edit/findings", json={
        "base_version_no": 2, "approve": True,
        "decisions": {name: "confirm" for name in edited["report"]["structured"]["findings"]},
    }).json()
    assert approved["index_ok"] and approved["report"]["structured"]["review_approved"]
    current = patient.call("GET", visit).json()["report"]
    assert current["version_no"] == 3 and current["source"] == "doctor_edit"
    indexed = get_session_collection(sid).get(where={"source": {"$in": ["doctor_report", "xray_finding"]}})
    assert indexed["ids"] and all(meta["version_no"] == 3 for meta in indexed["metadatas"])
    assert any("violet lantern" in text for text in indexed["documents"])
    assert any("Doctor-approved report" in text for text in indexed["documents"])
    assert not any("Preliminary AI report" in text for text in indexed["documents"])
    from session_store import ReportVersionChanged, get_recent_turns, log_turn
    try:
        log_turn(sid, "Outdated synthetic question", "SESSION_GROUNDED", "Outdated answer", report_version=1)
    except ReportVersionChanged:
        assert not get_recent_turns(sid)
    else:
        raise AssertionError("A superseded answer was written to chat history.")
    patient.call("POST", share, json={**grant, "allow": False})
    doctor.call("GET", review, 404)
    print("PASS patient consent, separate doctor editing and approval, patient readback, and corrected Chroma evidence.")

    for name, data, media, marker in (
        ("scan.png", scanned_report("PNG"), "image/png", "violet lantern"),
        ("report.pdf", pdf(), "application/pdf", "review marker"),
    ):
        transcript = patient.call("POST", "/workspace/report/transcribe",
                                  files={"image": (name, data, media)}).json()
        assert marker in transcript["extracted_text"].lower()
    rejected = patient.call("POST", "/workspace/session/ask", 503, json={
        "session_id": sid, "question": "Explain the changing evidence in this demonstration record.",
    })
    assert "authenticated" in rejected.json()["detail"]
    print("PASS local scanned-image and PDF transcription, and protected free-text Q&A.")


if __name__ == "__main__":
    run_full_rag() if os.getenv("MEDLUMINA_FULL_RAG") == "1" else run()
