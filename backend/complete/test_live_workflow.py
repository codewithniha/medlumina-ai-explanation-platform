"""Exercise the isolated backend with generated inputs and throwaway accounts."""
import base64
from contextlib import closing
from datetime import timedelta
from io import BytesIO
import os
import secrets

import httpx
import numpy as np
from PIL import Image, ImageDraw
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

import auth_core

BASE = "http://127.0.0.1:8091"
TOKEN = os.environ["MEDLUMINA_PRIVATE_TOKEN"]


class Client:
    def __init__(self):
        self.http = httpx.Client(base_url=BASE, timeout=70)
        self.csrf = None
        self.cookie = None

    def call(self, method, path, status=200, **kwargs):
        headers = {"Authorization": "Bearer " + TOKEN, **kwargs.pop("headers", {})}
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
    basic.call("POST", "/workspace/report/transcribe", 503, files={"image": ("synthetic.png", pixels, "image/png")})
    answer = basic.call("POST", "/workspace/session/ask", json={"session_id": sid, "question": "Show my report"}).json()
    assert "Synthetic demonstration report" in answer["answer"]
    assert basic.call("POST", "/workspace/session/history", json={"session_id": sid}).json()["turns"]
    second, _ = save(basic, output, pixels, patient_code=record["patient_code"])
    assert second["patient_code"] == record["patient_code"]
    assert basic.call("POST", "/workspace/session/ask", json={
        "session_id": second["session_id"], "question": "Compare previous visits",
    }).json()["classification"] == "TREND_COMPARISON"
    print("Actual 13-output CUDA inference, both maps, held-out metrics, patient records, PDF text, local Q&A and visits passed.")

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
    basic.call("POST", "/workspace/auth/logout")
    basic.call("GET", "/workspace/records", 401)
    print("Doctor report review, DICOM retention/download/de-identification/windowing, circle edits, version conflict, re-index and logout passed.")


if __name__ == "__main__":
    run()
