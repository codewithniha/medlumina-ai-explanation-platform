# Portable package verification

Verified on the cluster on 15 December 2026, Asia/Karachi, using a generated non-patient image. The portable source ran from a separate temporary directory. During verification, that directory had private copies of the selected fine-tuned checkpoint and the six pinned public BioViL-T files. Package imports came from the isolated directory. Network access for inference and access to training data were unnecessary.

| Check | Result |
| --- | --- |
| Selected checkpoint SHA-256 | bab206f5ccc79b30b005970ba1970c14ace5b1d4aae5dffc69ca351f32d4d976 |
| Matching calibration SHA-256 | 72df3f6ce972ae95dc86db126ccf54e28ae57debec25bfe98ab2a921aaef5909 |
| Pinned BioViL-T | All six files matched the verified SHA-256 manifest. Weights loaded in their expected architectures. |
| Inference on Linux | Passed on CPU and on CUDA with the original PyTorch CUDA 12.8 runtime and NVIDIA L40S. Both modes returned 13 findings, five calibrated probabilities and eight not_assessed statuses. |
| CUDA comparison | All 13 finding objects, the summary, classifier and phrase heatmap images, and the faithfulness output matched the unchanged original Post-hoc backend source exactly on the same synthetic PNG. |
| CPU numerical behavior | CPU and CUDA agreed on all reporting statuses for the synthetic image. The maximum difference among the five published probabilities was approximately 0.00304. CPU uses full precision and the original CUDA path uses mixed precision when supported. |
| Modules 3 and 5 outputs | The trained pipeline generated the structured report. Both heatmaps decoded as PNG. Targeted and random logit drops were finite. The original complete Module 5 visual-rendering source is retained. |
| Standalone CUDA API | Passed readiness, unauthorized bearer rejection, image inference, structured report and classifier masking through real loopback HTTP on a temporary port. |
| Module 4 handoff | Validated the JSON from integration_example.py against the original branch’s StartSessionRequest and AskRequest classes at 05a95eb. The payload separates the preliminary AI report and clinician-supplied report. No call to the teammate’s external LLM or medical service was needed. |
| Notebooks | Both copies passed nbformat validation and have zero outputs, execution counts and attachments. The optimized notebook’s code cells compiled. The historical notebook is supplied as sanitized source. |

The portable CPU CLI completed both heatmaps and the faithfulness check. The classification and summary step took roughly 8.4 seconds on the shared CPU and 0.67 seconds on the L40S for this one image. The CPU API process used approximately 1.7 GiB peak resident memory in the smoke test. During HTTP testing, CPU readiness, bearer authentication, analysis, and report generation responded. CPU HTTP faithfulness exceeded the test client’s 35-second deadline.

The original port 8090 had no listener, so the CUDA comparison used a separate process with the unchanged original Post-hoc backend source at e936798. This verification did not change or stop the existing applications. Windows execution was not performed. The tested MIMIC-derived fine-tuned checkpoint stays separate from the shareable archive pending an approved transfer. Calibration and aggregate evaluation files match the protected snapshot byte for byte.
