"""Convert a Post-hoc result into the original Module 4 POST /session/start body."""
import argparse
import json
from pathlib import Path


def module4_payload(result, doctor_report="", symptoms="", medicines=(), patient_code=""):
    findings = {}
    for finding in result["findings"]:
        detail = [finding["status"].replace("_", " "), finding["reason"].rstrip(".")]
        if finding["probability"] is not None:
            detail += [f"calibrated model probability {finding['probability']:.1%}",
                       f"lower threshold {finding['possible_threshold']:.1%}",
                       f"reporting threshold {finding['present_threshold']:.1%}"]
        findings[finding["name"]] = ". ".join(detail).strip() + "."
    findings["AI image summary"] = result["summary"]
    report = result.get("structured_report", {}).get("report", {}).get("full_report", "")
    if report:
        findings["AI-generated preliminary report"] = report
    for method, explanation in result.get("explanations", {}).items():
        name = explanation.get("finding")
        suffix = f" for {name.replace('_', ' ')}" if name else ""
        regions = explanation.get("regions") or []
        findings[f"{method.title()} visual evidence{suffix}"] = (
            f"{len(regions)} highlighted regions in the 512-pixel model preview. " + result["limitations"]
        )
        if explanation.get("verification"):
            verification = explanation["verification"]
            findings[f"Faithfulness check{suffix}"] = (
                f"Targeted masking changed the classifier logit by {verification['targeted_logit_drop']:.4f}; "
                f"random masking changed it by {verification['random_logit_drop']:.4f}."
            )
    return {"doctor_report": doctor_report, "xray_findings": findings,
            "prescribed_medicines": list(medicines), "symptoms": symptoms,
            "patient_code": patient_code, "explanation_level": "simple"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prediction", type=Path)
    parser.add_argument("--doctor-report", type=Path, help="Optional clinician-supplied text file")
    parser.add_argument("--output", type=Path, default=Path("module4-request.json"))
    args = parser.parse_args()
    result = json.loads(args.prediction.read_text(encoding="utf-8"))
    report = args.doctor_report.read_text(encoding="utf-8") if args.doctor_report else ""
    args.output.write_text(json.dumps(module4_payload(result, doctor_report=report), indent=2,
                                      ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print("Saved the original Module 4 request body to", args.output)
