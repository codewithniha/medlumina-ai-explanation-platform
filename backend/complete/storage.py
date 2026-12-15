"""Build an immutable AI visit version from an authenticated live case."""
import hashlib

from fastapi import HTTPException
import torch

from backend.live.service import ExplainQuery, load_image
from medlumina_mimic.inference import Module3Pipeline
import redraw


def from_model(service, owner_id, case_id, xray, entered_report):
    with service.exclusive():
        case = service.case(case_id, owner_id)
        if hashlib.sha256(xray).hexdigest() != case.image_hash:
            raise HTTPException(422, "The saved image must match the image used for analysis.")
        rows = case.findings
        summary = case.summary
        with torch.inference_mode():
            module3 = Module3Pipeline(service.pipeline).generate_report(load_image(xray))
        if any(module3["scores"][row["id"]]["status"] != row["status"] for row in rows):
            raise HTTPException(409, "The report scores changed. Run the analysis again before saving.")
    side = redraw.canvas_side(xray)
    finding_details = {}
    for row in rows:
        if row["status"] not in {"present", "possible"}:
            continue
        result = service.explanation(
            ExplainQuery(case_id=case_id, finding=row["id"], method="classifier"), owner_id,
        )
        regions = [
            {"center_xy": [min(side, max(0, round(value * side / 512))) for value in region["center_xy"]],
             "radius_px": max(1, round(region["radius_px"] * side / 512))}
            for region in result["regions"]
        ]
        finding_details[row["id"]] = {
            "probability": row["probability"], "method": "Fine-tuned BioViL-T",
            "status": row["status"], "canvas_px": side, "regions": regions,
            "region_count": len(regions), "localized": bool(regions),
        }

    structured = {
        "mode": "image_and_report" if entered_report else "image_only",
        "diseases_visualized": list(finding_details), "diseases_qualified_not_shown": [],
        "findings": finding_details, "model_findings": rows,
        "model_name": "Fine-tuned BioViL-T", "classifier_id": service.pipeline.classifier_id,
        "model_summary": summary,
        "entered_report": entered_report, "module3_report": module3["report"],
    }
    text = "AI IMAGE SUMMARY\n" + summary + "\n\nSTRUCTURED AI REPORT\n" + module3["report"]["full_report"]
    if entered_report:
        text += "\n\nSUPPLIED REPORT\n" + entered_report
    images = {"xray": xray}
    if finding_details:
        images.update(redraw.make_images(xray, finding_details, side) or {})
    return structured, text, images
