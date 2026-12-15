"""One checkpoint-backed predictor for Modules 2, 3, and 5."""

from dataclasses import asdict
from pathlib import Path

import torch
from scipy.special import expit
from torch import nn
from torch.nn import functional as F

from .abnormality_detector import DetectedAbnormality
from .anatomy import get_content_bbox
from .annotate import draw_annotated_xray
from .biomarker_localization import draw_encircled_biomarkers
from .compare import make_side_by_side
from .data import DISEASES, decode
from .evaluation import Calibration
from .findings_characterizer import characterize
from .model import DIM, REVISION, PretrainedGrounding, text_engine
from .regions import find_biomarker_regions
from .report_generator import generate_findings_report
from .report_parser import extract_positive_diseases
from .structured_report import generate_report
from .training import load_classifier, sha256, workspace_path


class Module2Pipeline:
    def __init__(self, model, *, checkpoint=None, calibration=None, fusion_checkpoint=None):
        self.model = model
        self.diseases = DISEASES
        if checkpoint is None:
            self.method, self.classifier_id = "zero_shot", f"zero_shot:{REVISION}"
            self.model.load_prompts()
        else:
            path = Path(checkpoint).expanduser().resolve(strict=True)
            self.method = load_classifier(model, path)
            self.classifier_id = sha256(path)
        self.calibration = Calibration.load(calibration, self.classifier_id) if calibration else None
        self.pretrained_grounding = None
        self.fusion = None
        if fusion_checkpoint is not None:
            # The original Module 2 checkpoint names its layers proj.*.
            self.fusion = nn.Sequential(nn.Linear(2 * DIM, 256), nn.GELU(), nn.LayerNorm(256))
            state = torch.load(workspace_path(fusion_checkpoint), map_location="cpu", weights_only=True)
            self.fusion.load_state_dict({name.removeprefix("proj."): weight for name, weight in state.items()}, strict=True)
            self.fusion.to(model.device).eval().requires_grad_(False)
        self.model.eval()

    @torch.inference_mode()
    def analyze(self, image, prob_threshold=0.5):
        gray = decode(image)
        visual = self.model.visual(gray)
        logits = self.model.logits(visual["global"], self.method)[0].float().cpu().numpy()
        scores = {}
        for i, disease in enumerate(self.diseases):
            value = float(logits[i])
            if self.calibration is None:
                threshold, probability, status, validated = prob_threshold, expit(value), "", False
                positive = bool(probability >= threshold)
            else:
                probability, status = self.calibration.score(disease, value)
                record = self.calibration.records[disease]
                threshold, validated = record["present"], record["validated"]
                status = status.item()
                positive = status == "present"
            scores[disease] = {
                "positive_prob": float(probability), "negative_prob": float(1 - probability),
                "raw_logit": value, "threshold": float(threshold), "status": status,
                "predicted_positive": positive, "validated": validated, "method": self.method,
                "rank_score": float(probability - threshold),
            }
        return gray, visual, scores

    def localize(self, visual, disease, polarity="positive"):
        if polarity not in {"positive", "negative"}:
            raise ValueError("polarity must be positive or negative")
        grid = self.model.contribution(visual, disease, self.method)
        return self.model.map_to_image(grid if polarity == "positive" else -grid, visual["padded_image"])

    def ground_pretrained(self, visual, disease, polarity="positive"):
        if self.pretrained_grounding is None:
            self.pretrained_grounding = PretrainedGrounding(self.model)
        return self.pretrained_grounding.map(visual, disease, polarity)

    @torch.inference_mode()
    def fuse(self, visual, diseases=(), report_text=None):
        """Return the image/text joint vector for the optional Module 2 handoff."""
        if report_text is not None:
            engine = text_engine(self.model.directory)
            text = engine.get_embeddings_from_prompt([report_text], normalize=True, verbose=False)
            text = text.to(self.model.device).float()
        else:
            indices = [self.diseases.index(d) for d in diseases]
            text = (F.normalize(self.model.load_prompts()[indices, 0].mean(dim=0, keepdim=True), dim=-1)
                    if indices else torch.zeros_like(visual["global"]))
        combined = torch.cat((visual["global"], text), dim=-1)
        return self.fusion(combined) if self.fusion is not None else combined

    def screen(self, image, localize="positive", prob_threshold=0.5):
        _, visual, scores = self.analyze(image, prob_threshold)
        positive = [d for d, row in scores.items() if row["predicted_positive"]]
        if localize == "positive":
            requested = positive
        elif localize == "all":
            requested = self.diseases
        elif localize is None:
            requested = ()
        else:
            requested = [localize] if isinstance(localize, str) else localize
        heatmaps = {
            d: {polarity: self.localize(visual, d, polarity) for polarity in ("positive", "negative")}
            for d in requested
        }
        return {
            "classifier_id": self.classifier_id, "method": self.method,
            "scores": scores, "positive_diseases": positive,
            "heatmaps": heatmaps, "explanation": "active_classifier_logit_contribution",
        }

    def generate(self, image, report_text=None, prob_threshold=0.5, region_threshold=0.5):
        _, visual, scores = self.analyze(image, prob_threshold)
        matched = extract_positive_diseases(report_text, self.diseases) if report_text is not None else None
        positive = list(matched) if matched is not None else [d for d, row in scores.items() if row["predicted_positive"]]
        regions = {d: find_biomarker_regions(self.localize(visual, d), threshold=region_threshold)
                   for d in positive}
        labels = {d: {"probability": scores[d]["positive_prob"], "regions": regions[d]} for d in positive}
        report = (generate_findings_report(scores, positive, self.diseases) if matched is None
                  else {"findings_section": report_text, "impression_section": "", "full_report": report_text})
        return {
            "classifier_id": self.classifier_id, "scores": scores, "positive_diseases": positive,
            "regions": regions, "report": report, "report_matches": matched,
            "annotated_image": draw_encircled_biomarkers(visual["padded_image"], labels),
            "explanation": "active_classifier_logit_contribution",
        }


class Module3Pipeline:
    def __init__(self, m2_pipeline):
        self.m2 = m2_pipeline

    def generate_report(self, image, prob_threshold=0.5, region_threshold=0.5):
        gray, visual, scores = self.m2.analyze(image, prob_threshold)
        detections = {}
        for disease, score in scores.items():
            regions = []
            if score["predicted_positive"]:
                heatmap = self.m2.localize(visual, disease)
                regions = find_biomarker_regions(heatmap, threshold=region_threshold)
            detections[disease] = DetectedAbnormality(
                disease, score["positive_prob"], score["threshold"], score["method"],
                score["predicted_positive"], regions=regions,
                status=score["status"], validated=score["validated"],
            )
        side = visual["padded_image"].width
        findings = characterize(detections, gray, side, prob_threshold)
        has_calibration = self.m2.calibration is not None
        report = generate_report(
            findings, self.m2.diseases, prob_threshold,
            possible=[d for d, s in scores.items() if s["status"] == "possible"] if has_calibration else None,
            not_assessed=[d for d, s in scores.items() if s["status"] == "not_assessed"] if has_calibration else None,
        )
        return {
            "classifier_id": self.m2.classifier_id, "scores": scores, "diseases_screened": self.m2.diseases,
            "findings_reported": [finding.disease for finding in findings],
            "findings": {finding.disease: asdict(finding) for finding in findings},
            "report": report, "content_bbox_estimated": get_content_bbox(gray, side)["estimated"],
            "explanation": "active_classifier_logit_contribution",
        }


class Module5Pipeline:
    def __init__(self, m2_pipeline):
        self.m2 = m2_pipeline

    def explain(self, image, report_text=None, prob_threshold=0.5, region_threshold=0.5,
                max_regions_per_disease=3, max_diseases_to_show=5, side_by_side=True):
        _, visual, scores = self.m2.analyze(image, prob_threshold)
        matched = extract_positive_diseases(report_text, self.m2.diseases) if report_text is not None else None
        qualified = list(matched) if matched is not None else [d for d, s in scores.items() if s["predicted_positive"]]
        qualified.sort(key=lambda d: scores[d]["rank_score"], reverse=True)
        shown = qualified[:max_diseases_to_show]
        omitted = qualified[len(shown):]
        findings = {}
        for disease in shown:
            heatmap = self.m2.localize(visual, disease)
            regions = find_biomarker_regions(heatmap, threshold=region_threshold)
            score = scores[disease]
            findings[disease] = {
                "probability": score["positive_prob"], "regions": regions, "region_count": len(regions),
                "localized": bool(regions), "method": score["method"], "status": score["status"],
                **({"source_sentence": matched[disease]["sentence"]} if matched is not None else {}),
            }
        annotated = draw_annotated_xray(
            visual["padded_image"], findings, max_regions_per_disease=max_regions_per_disease,
            omitted_count=len(omitted),
        )
        return {
            "classifier_id": self.m2.classifier_id, "scores": scores,
            "mode": "image_and_report" if matched is not None else "image_only",
            "diseases_visualized": shown, "diseases_qualified_not_shown": omitted,
            "findings": findings, "annotated_image": annotated,
            "comparison_image": make_side_by_side(visual["padded_image"], annotated) if side_by_side else None,
            "explanation": "active_classifier_logit_contribution",
        }
