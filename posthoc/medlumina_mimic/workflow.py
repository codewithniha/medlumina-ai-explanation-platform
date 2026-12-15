"""Explicit stages for the optimized notebook."""

import hashlib
import json
import logging
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import torch
from PIL import Image

from .data import DISEASES, KEYS, XrayDataset, collate_images, loader, prepare_partitions, preprocessing
from .evaluation import deletion_pair, evaluate, faithfulness, fit_calibration, write_json
from .inference import Module2Pipeline, Module3Pipeline, Module5Pipeline
from .model import Classifier, DIM, runtime, snapshot
from .training import (WORKSPACE, TrainSettings, apply_delta, collect, delta, feature_logits, fit,
                       macro_ap, masked_terms, save_compact, sha256, workspace_path)


RUN_DIR = WORKSPACE / "medlumina_runs"
LOGGER = logging.getLogger(__name__)


def image_loader(frame, model, settings, workers, *, augment=False):
    return loader(
        XrayDataset(frame, preprocessing(augment)),
        batch_size=settings.batch_size, workers=workers, device=model.device,
        shuffle=augment, seed=settings.seed,
    )


def _cohort_id(partitions):
    digest = hashlib.sha256()
    for name in ("fit", "selection", "calibration"):
        digest.update(name.encode())
        values = pd.util.hash_pandas_object(partitions[name][KEYS + list(DISEASES)], index=False)
        digest.update(values.to_numpy().tobytes())
    return digest.hexdigest()


def fresh_model(seed=42):
    torch.manual_seed(seed)
    return Classifier(snapshot(), runtime())


def _reference(features, count):
    reference = torch.full((count, DIM), torch.nan)
    reference[features.row] = features.x
    return reference


def _reset_head(model, seed):
    torch.manual_seed(seed)
    model.head.reset_parameters()


def run_training(model, partitions, settings, *, workers=4, output=RUN_DIR,
                 compare_loss=None, activation_checkpointing=False, compile_model=False,
                 resume=False):
    output = workspace_path(output)
    state_path = output / "training_state.json"
    if compare_loss not in {None, "focal", "asymmetric"}:
        raise ValueError("Optional comparison must be focal or asymmetric")
    if not resume and (state_path.exists() or any(output.glob("*.pt"))):
        raise FileExistsError("Choose a new run directory or enable resumption for this run")
    if resume and not state_path.is_file() and any(output.glob("*.pt")):
        raise ValueError("Existing checkpoints are missing their run state")
    cohort = _cohort_id(partitions)
    key = {"settings": asdict(settings), "loss_comparison": compare_loss,
           "cohort": cohort, "workers": workers, "checkpoint_activations": activation_checkpointing,
           "compile": compile_model}
    state = {"key": key, "probe": [], "fine": []}
    if resume and state_path.is_file():
        state = json.loads(state_path.read_text())
        if state["key"] != key:
            raise ValueError("Resume configuration or available development cohort changed")
    write_json(state, state_path)
    apply_delta(model, delta(model, "linear_probe", 0))
    model.activation_checkpointing = activation_checkpointing
    fit_batches = image_loader(partitions["fit"], model, settings, workers)
    selection = image_loader(partitions["selection"], model, settings, workers)
    if compile_model:
        batch, _ = next(iter(fit_batches))
        if batch is None:
            raise ValueError("Compilation check needs one readable image batch")
        model.enable_compile(batch[0].to(model.device))
    LOGGER.info("Extracting frozen fitting embeddings")
    frozen_fit = collect(model, fit_batches)
    LOGGER.info("Extracting frozen model-selection embeddings")
    frozen_selection = collect(model, selection)
    model.load_prompts()
    zero_ap = feature_logits(model, frozen_selection, "zero_shot")
    zero_selection = macro_ap(frozen_selection.y.numpy(), zero_ap)
    probe_path = output / "linear_probe.pt"
    probe_trials = [settings, replace(settings, head_lr=settings.head_lr * 3)]
    for index, trial in enumerate(probe_trials):
        if index < len(state["probe"]):
            continue
        LOGGER.info("Linear probe trial %d/%d | head LR=%g", index + 1, len(probe_trials), trial.head_lr)
        _reset_head(model, trial.seed)
        best, score, history = fit(
            model, frozen_fit.batches(trial, model.device), frozen_selection, frozen_fit.y, trial,
        )
        if not state["probe"] or score > max(r["selection_macro_ap"] for r in state["probe"]):
            save_compact(best, probe_path)
        state["probe"].append({"settings": asdict(trial), "selection_macro_ap": score, "epochs": history})
        write_json(state, state_path)

    reference = _reference(frozen_fit, len(partitions["fit"]))
    counts = {"fit_unreadable": frozen_fit.unreadable, "selection_unreadable": frozen_selection.unreadable}
    targets = frozen_fit.y
    del frozen_fit, frozen_selection, fit_batches
    candidates = [settings, replace(settings, backbone_lr=settings.backbone_lr / 2)]
    if compare_loss:
        candidates.append(replace(settings, loss=compare_loss))
    fine_path = output / "fine_tuned.pt"
    progress = output / "fine_resume.pt"
    probe = torch.load(probe_path, map_location="cpu", weights_only=True)
    for index, trial in enumerate(candidates):
        if index < len(state["fine"]):
            continue
        LOGGER.info("Fine-tuning trial %d/%d | backbone LR=%g | head LR=%g | loss=%s",
                    index + 1, len(candidates), trial.backbone_lr, trial.head_lr, trial.loss)
        _reset_head(model, trial.seed)
        apply_delta(model, probe, "linear_probe")
        train = image_loader(partitions["fit"], model, trial, workers, augment=True)
        identity = f"{cohort}:candidate:{index}"
        reuse_progress = False
        if resume and progress.exists():
            # A crash can occur after recording a completed candidate and
            # before removing its epoch checkpoint.
            previous = torch.load(progress, map_location="cpu", weights_only=True)
            reuse_progress = previous["key"]["cohort"] == identity
            del previous
        best, score, history = fit(
            model, train, selection, targets, trial, tune=True, anchor=reference,
            resume_file=progress, resume=reuse_progress, identity=identity,
        )
        if not state["fine"] or score > max(r["selection_macro_ap"] for r in state["fine"]):
            save_compact(best, fine_path)
        state["fine"].append({"settings": asdict(trial), "selection_macro_ap": score, "epochs": history})
        write_json(state, state_path)
        progress.unlink(missing_ok=True)
    model.compiled_embedding = None
    model.activation_checkpointing = False
    predictor = Module2Pipeline(model, checkpoint=fine_path)
    LOGGER.info("Re-embedding the calibration cohort with the selected checkpoint")
    calibration = collect(model, image_loader(partitions["calibration"], model, settings, workers))
    calibrator = fit_calibration(
        feature_logits(model, calibration, predictor.method), calibration.y.numpy(),
        calibration.groups.numpy(), predictor.classifier_id, seed=settings.seed,
    )
    calibrator.save(output / "calibration.json")
    summary = {
        "zero_shot_selection_macro_ap": zero_selection,
        "probe_selection_macro_ap": max(r["selection_macro_ap"] for r in state["probe"]),
        "fine_tune_selection_macro_ap": max(r["selection_macro_ap"] for r in state["fine"]),
        "calibration_images": len(calibration.y), "calibration_unreadable": calibration.unreadable,
        "validated_diseases": sum(rec["validated"] for rec in calibrator.records.values()),
        **counts,
    }
    write_json(summary, output / "training_summary.json")
    return summary


def evaluate_locked(model, test, settings, *, workers=4, output=RUN_DIR, bootstrap=200, deletion_cases=30):
    output = workspace_path(output)
    frozen = Module2Pipeline(model, checkpoint=output / "linear_probe.pt")
    batches = image_loader(test, model, settings, workers)
    features = collect(model, batches)
    baseline = feature_logits(model, features, "zero_shot")
    probe = feature_logits(model, features, frozen.method)
    labels, patients, rows = features.y.numpy(), features.groups.numpy(), features.row
    results = {
        "pretrained_zero_shot": evaluate(baseline, labels, patients, bootstrap=bootstrap),
        "linear_probe": evaluate(probe, labels, patients, bootstrap=bootstrap),
    }
    active = Module2Pipeline(model, checkpoint=output / "fine_tuned.pt", calibration=output / "calibration.json")
    updates = collect(model, batches)
    if not torch.equal(rows, updates.row) or not np.array_equal(labels, updates.y.numpy(), equal_nan=True):
        raise ValueError("The readable test cohort changed between ablations. Re-run with a stable snapshot.")
    logits = feature_logits(model, updates, active.method)
    results["fine_tuned"] = evaluate(logits, labels, patients, bootstrap=bootstrap)
    results["calibrated_final"] = evaluate(logits, labels, patients, active.calibration, bootstrap=bootstrap)
    report = {
        "ablation": results, "unreadable_test_images": updates.unreadable,
        "faithfulness": faithfulness(model, test, active.method, limit=deletion_cases, seed=settings.seed),
        "classifier_id": active.classifier_id,
    }
    write_json(report, output / "test_aggregates.json")
    return report


def smoke_test(settings=TrainSettings(), *, limit=24, workers=2):
    """Exercise the actual models on bounded development data and report only aggregates."""
    torch.set_num_threads(min(torch.get_num_threads(), 4))
    model = fresh_model(settings.seed)
    trial = replace(settings, epochs=2, patience=2, batch_size=min(settings.batch_size, 8))
    partitions, summary = prepare_partitions(seed=trial.seed, limit=limit)
    fit_batches = image_loader(partitions["fit"], model, trial, workers)
    selected = image_loader(partitions["selection"], model, trial, workers)
    frozen_train, frozen_val = collect(model, fit_batches), collect(model, selected)
    prompts = model.load_prompts()
    assert prompts.shape == (len(DISEASES), 2, DIM)
    assert frozen_train.x.shape[1] == DIM
    assert feature_logits(model, frozen_val, "zero_shot").shape == (len(frozen_val.y), len(DISEASES))
    raw = torch.tensor([[0.2, 0.1, -0.4, 0.5]], requires_grad=True)
    target = torch.tensor([[1., float("nan"), -1., 0.]])
    loss, count = masked_terms(raw, target, torch.ones(4))
    loss.backward()
    assert count == 2 and torch.equal(raw.grad[0, 1:3], torch.zeros(2))

    with TemporaryDirectory(prefix=".medlumina-smoke-", dir=WORKSPACE) as directory:
        root = Path(directory)
        unreadable = root / "unreadable.jpg"
        unreadable.write_bytes(b"invalid image")
        dummy = pd.DataFrame({
            "path": [root / "missing.jpg", unreadable],
            "subject_id": [1, 2],
            **{d: [0, 1] for d in DISEASES},
        })
        invalid = XrayDataset(dummy, preprocessing())
        assert collate_images([invalid[0], invalid[1]]) == (None, 2)
        progress = root / "resume.pt"
        probe, _, history = fit(
            model, frozen_train.batches(trial, model.device), frozen_val, frozen_train.y, trial,
            resume_file=progress, identity="smoke", stop_after=1,
        )
        assert len(history) == 1
        probe, _, history = fit(
            model, frozen_train.batches(trial, model.device), frozen_val, frozen_train.y, trial,
            resume_file=progress, resume=True, identity="smoke",
        )
        assert len(history) == 2 and history[-1]["epoch"] == 2
        probe_path = root / "probe.pt"
        save_compact(probe, probe_path)
        loaded_probe = Module2Pipeline(model, checkpoint=probe_path)
        assert loaded_probe.method == "linear_probe"
        reference = _reference(frozen_train, len(partitions["fit"]))
        tuned, _, history = fit(
            model, image_loader(partitions["fit"], model, trial, workers, augment=True),
            selected, frozen_train.y, replace(trial, epochs=1), tune=True,
            anchor=reference, stage_override=1,
        )
        assert history[0]["optimizer_steps"] > 0 and tuned["backbone"]
        assert all(not p.requires_grad for p in model.image.projector.parameters())
        expected = feature_logits(model, collect(model, selected), "fine_tuned")
        tuned_path = root / "fine.pt"
        save_compact(tuned, tuned_path)
        # Perturb the live head before loading to prove the saved weights
        # are used, then compare logits across the complete reload.
        _reset_head(model, trial.seed + 100)
        predictor = Module2Pipeline(model, checkpoint=tuned_path)
        np.testing.assert_allclose(
            feature_logits(model, collect(model, selected), predictor.method),
            expected, rtol=1e-5, atol=1e-5,
        )
        calibration_data = collect(model, image_loader(partitions["calibration"], model, trial, workers))
        calibration = fit_calibration(
            feature_logits(model, calibration_data, predictor.method), calibration_data.y.numpy(),
            calibration_data.groups.numpy(), sha256(tuned_path), min_class_patients=2,
        )
        calibration_path = root / "calibration.json"
        calibration.save(calibration_path)
        predictor = Module2Pipeline(model, checkpoint=tuned_path, calibration=calibration_path)
        assert predictor.calibration.classifier_id == predictor.classifier_id
        # Exercise reports and images using generated pixels only. No
        # patient-derived visualization or report leaves this process.
        generated = Image.fromarray(np.random.default_rng(42).integers(0, 256, (160, 144), dtype=np.uint8))
        screen = predictor.screen(generated, localize=["cardiomegaly"])
        generated_report = predictor.generate(generated, report_text="Cardiomegaly is present.")
        report = Module3Pipeline(predictor).generate_report(generated)
        visual_result = Module5Pipeline(predictor).explain(generated, report_text="Cardiomegaly is present.")
        assert screen["scores"] == report["scores"] == visual_result["scores"]
        assert visual_result["diseases_visualized"] == ["cardiomegaly"]
        assert generated_report["positive_diseases"] == ["cardiomegaly"]
        assert visual_result["annotated_image"].size[0] >= generated.width
        assert "full_report" in report["report"]
        _, visual, scores = predictor.analyze(generated)
        assert predictor.fuse(visual, ["cardiomegaly"]).shape == (1, 2 * DIM)
        assert predictor.ground_pretrained(visual, "cardiomegaly").shape == (160, 160)
        contribution = model.contribution(visual, "cardiomegaly", predictor.method)
        index = DISEASES.index("cardiomegaly")
        assert abs(float(contribution.mean()) + float(model.head.bias[index].detach())
                   - scores["cardiomegaly"]["raw_logit"]) < 2e-4
        target_drop, random_drop = deletion_pair(
            model, visual, "cardiomegaly", predictor.method, torch.Generator().manual_seed(42), random_repeats=1,
        )
        assert np.isfinite([target_drop, random_drop]).all()
        aggregate = evaluate(
            expected, frozen_val.y.numpy(), frozen_val.groups.numpy(), bootstrap=0,
        )
        assert len(aggregate) == len(DISEASES)
        groups = np.repeat(np.arange(60), 2)
        synthetic = np.broadcast_to((groups % 2)[:, None], (len(groups), len(DISEASES))).copy()
        logits = (2 * synthetic - 1).astype(float)
        fitted = fit_calibration(logits, synthetic, groups, "synthetic")
        metrics = evaluate(logits, synthetic, groups, fitted, bootstrap=24)
        assert all(record["validated"] for record in fitted.records.values())
        assert all(row["auroc"] == 1.0 and row["patient_bootstrap_95ci"]["auroc"] == [1., 1.]
                   for row in metrics)
    return {
        "status": "passed", "device": str(model.device), "prompt_shape": list(prompts.shape),
        "held_out_test_opened": False, "available_development": {k: v["available"] for k, v in summary.items()},
        "readable_development": {"fit": len(frozen_train.y), "selection": len(frozen_val.y),
                                 "calibration": len(calibration_data.y)},
        "checks": ["missing/unreadable skip", "masked gradients", "probe resume",
                   "fine-tuned checkpoint logit round-trip", "calibration binding",
                   "patient-grouped calibration and confidence intervals", "shared Modules 2/3/5 outputs",
                   "Module 2 fusion and separate pretrained grounding", "active-classifier deletion"],
    }
