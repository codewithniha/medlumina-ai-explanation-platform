"""Run the preserved Post-hoc pipeline on one frontal chest X-ray."""
import argparse
import base64
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"))
    parser.add_argument("--finding", help="Supported finding ID for both heatmaps and faithfulness")
    parser.add_argument("--output", type=Path, default=Path("prediction.json"))
    args = parser.parse_args()
    if args.device:
        os.environ["MEDLUMINA_DEVICE"] = args.device

    from api import ExplainQuery, Service, build_report

    service = Service()
    payload = args.image.read_bytes()
    result = service.analyze(payload)
    result["structured_report"] = build_report(service, payload)
    if args.finding:
        result["explanations"] = {}
        for method in ("classifier", "phrase"):
            explanation = service.explanation(ExplainQuery(case_id=result["case_id"], finding=args.finding,
                                                            method=method, verify=method == "classifier"))
            explanation["finding"] = args.finding
            if explanation["overlay"]:
                output = args.output.with_suffix(f".{method}.png")
                output.write_bytes(base64.b64decode(explanation["overlay"].split(",", 1)[1]))
                explanation["overlay_file"] = output.name
            result["explanations"][method] = explanation
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print(f"Saved {len(result['findings'])} findings and the structured report to {args.output}")


if __name__ == "__main__":
    main()
