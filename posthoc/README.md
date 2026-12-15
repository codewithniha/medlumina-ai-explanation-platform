# MedLumina Post-hoc

This package contains the selected MedLumina BioViL-T inference code for Modules 2, 3 and 5. It includes the model architecture, preprocessing, original prompt registry, calibrated thresholds, report builder, visual explanations, faithfulness checks and training/evaluation source. The API remains independent of the teammate’s original Module 4.

## 1. Set up Python

Use 64-bit Python 3.13. The verified GPU configuration used PyTorch 2.9.1 with CUDA 12.8, torchvision 0.24.1 and an NVIDIA L40S. The verified CPU path used the same Python and Torch release with CUDA disabled. A practical starting point is 8 GB of available system RAM, about 6 GB of available disk for dependencies and model resources, and 4 GB of available VRAM for GPU inference. These are planning estimates. Large source images or running several processes on one machine increase memory use.

Linux, CPU:

    cd MedLumina_PostHoc_Complete
    python3.13 -m venv .venv
    .venv/bin/python -m pip install torch==2.9.1 torchvision==0.24.1 --index-url https://download.pytorch.org/whl/cpu
    .venv/bin/python -m pip install -r requirements.txt -c constraints-verified-linux.txt

Windows PowerShell, CPU:

    cd MedLumina_PostHoc_Complete
    py -3.13 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install torch==2.9.1 torchvision==0.24.1 --index-url https://download.pytorch.org/whl/cpu
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

For NVIDIA CUDA 12.8 on either platform, use https://download.pytorch.org/whl/cu128 in the Torch install command. PyTorch’s public installation matrix lists the matching Linux and Windows wheels. The package was exercised on Linux. [Pinned Torch wheel instructions](https://pytorch.org/get-started/previous-versions/#v291)

## 2. Supply the two model resources

Run the following with the virtual environment’s interpreter. The Linux example uses its executable path. On Windows use .\.venv\Scripts\python.exe in the same commands.

    .venv/bin/python fetch_biovil.py
    .venv/bin/python install_checkpoint.py "/authorized/path/to/fine_tuned.pt"

The first command fetches the six public Microsoft BioViL-T files at revision 301f526e823b805d3fe712d0cf06a66f042789c5 and verifies each SHA-256. The download is approximately 551 MB. Use MEDLUMINA_BIOVIL_DIR to use an independently obtained copy of those verified files without a new download. The second command checks the private selected weights and copies them into medlumina_runs. Once both resources are present, inference works offline and needs no training data or retraining. Paths can be set in a local .env file. [Upstream BioViL-T model](https://huggingface.co/microsoft/BiomedVLP-BioViL-T/tree/301f526e823b805d3fe712d0cf06a66f042789c5)

### Checkpoint access

The shareable ZIP contains source and matching aggregate calibration and results. Redistribution approval for the trained weights to the recipient could not be established. The MIMIC-CXR-JPG data agreement restricts access to credentialed data, and PhysioNet’s derived-project instructions require access controls at least as restrictive as the source. Obtain written instructions for the actual derived weights from the lab or data steward. Then have the steward place an authorized copy in the recipient’s approved private workspace or provide access through a credentialed release. The verification script accepts only the selected SHA-256:

    bab206f5ccc79b30b005970ba1970c14ace5b1d4aae5dffc69ca351f32d4d976

The shared ZIP and any public repository must remain separate from the private weight transfer. [MIMIC-CXR-JPG data agreement](https://physionet.org/content/mimic-cxr-jpg/view-dua/2.1.0/) · [PhysioNet derived-project guidance](https://physionet.org/about/publish/#derived-projects)

## 3. Test one image

    .venv/bin/python predict.py examples/synthetic-xray.png --device cpu --finding cardiomegaly --output prediction.json

Use --device cuda for the original GPU path, or omit it to select automatically. The JSON contains the original Module 2 finding output and a Module 3 generated report. The additional files prediction.classifier.png and prediction.phrase.png show the respective overlays when evidence exists. The classifier entry contains targeted and random masking logit drops. The 13 output labels include five with validated probability calibration. The remaining labels carry not_assessed status and null public probabilities. The supplied image is drawn synthetic data for testing.

The complete Module 5 visual renderer is directly callable as Module5Pipeline(...).explain(image) from medlumina_mimic.inference. Module 2, Module 3 and Module 5 consume the same Module2Pipeline instance. The optimized notebook shows the module construction. Its training and held-out evaluation are disabled by default. If running either explicitly, keep output in research_runs and use only independently authorized data. The historical notebook is included as sanitized source for reference.

## 4. Start the Post-hoc API

Copy .env.example to .env and set MEDLUMINA_PRIVATE_TOKEN to a private value at least 32 characters long. Generate one locally with the package interpreter:

    .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(48))"

Start the API on the recipient’s machine:

    .venv/bin/python api.py --port 8090

The service binds to 127.0.0.1. Send Authorization: Bearer YOUR_LOCAL_TOKEN with requests. Use an available alternate port if 8090 is occupied.

| Route | Request | Response |
| --- | --- | --- |
| GET /health | No body | Readiness, device, selected SHA-256, number of modeled and supported findings |
| POST /analyze | Chest-image bytes with Content-Type application/octet-stream | case_id, model, findings, summary, limitations, preview PNG data URI, elapsed_ms |
| POST /report | Same image bytes | classifier_id, findings_reported, findings, report with full_report, content_bbox_estimated and explanation method |
| POST /explain | JSON with case_id, finding, method classifier or phrase, optional polarity positive or negative and verify boolean | overlay PNG data URI or null, regions in 512-pixel preview coordinates, optional verification and elapsed_ms |
| POST /summarize-report | JSON object with report text | Terms, meanings, source excerpts and mention statuses |
| GET /performance | No body | Shareable held-out aggregate measures |
| POST /forget | JSON object with case_id | Removes that temporary analysis from memory |

Use static frontal X-ray PNG or JPEG images. The underlying service also accepts static WebP, GIF and BMP images. The service accepts up to 20 MiB. On CPU, the optional faithfulness check reruns inference several times and can take over 35 seconds on shared hardware. For a browser, send the raw image bytes rather than a multipart form. The API is for research use. A clinician should interpret results.

## 5. Connect to the original Module 4

Keep Module 4 at your teammate’s GitHub branch feature/doctor-patient-dashboards, verified at 05a95eb. It can run separately on port 8001. The Post-hoc package exports the exact request body her indexer expects. [Teammate’s Module 4 branch](https://github.com/codewithniha/medlumina-ai-explanation-platform/tree/feature/doctor-patient-dashboards)

    .venv/bin/python integration_example.py prediction.json --output module4-request.json

The helper writes local JSON and makes no network calls. A true clinician-supplied report can be supplied as --doctor-report approved-report.txt. The model-generated report belongs in xray_findings, clearly labeled as preliminary. Scores, statuses, concept explanations, region counts and faithfulness are plain strings within that mapping. Full structured findings and visual data stay in the separate Post-hoc JSON and PNGs.

Her API sequence is:

1. Use her normal login, POST /auth/login with email and password. Keep the returned session cookie in the same client. Use the response csrf_token as the X-CSRF-Token header on the following POSTs.
2. POST the content of module4-request.json to /session/start as application/json. It has doctor_report, xray_findings, prescribed_medicines, symptoms, explanation_level and patient_code. The response contains session_id, chunks_indexed, explanation_level, patient_id and patient_code.
3. POST a JSON object such as {"session_id":"the-returned-id","question":"What does the X-ray show?"} to /session/ask in the same authenticated session. Her response contains classification, answer, retrieved_session_chunks, retrieved_kb_chunks, confidence and insufficient_session_data.

The original Module 4 LLM and credentials are maintained in her workspace. Use the synthetic image and report for integration testing. Any patient data handling must follow the separately approved deployment and dataset terms.

## Download from VS Code

Open the project folder in the remote VS Code Explorer and locate MedLumina_PostHoc_Complete.zip. Right-click the ZIP and choose **Download**. Extract the ZIP before running the commands above.
