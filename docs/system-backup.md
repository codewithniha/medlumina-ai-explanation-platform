# MedLumina system backup and restore

This branch preserves the integrated port 3004 frontend and server source,
doctor and patient workflows, the Module 4 pipeline and its static knowledge
base, and the exact Post-hoc Python modules used by the CUDA worker. The
[portable Post-hoc package](../posthoc/README.md) includes the inference API,
setup scripts, sanitized notebooks, synthetic X-ray, calibrated thresholds,
and aggregate evaluation results. Zuriyat’s original Module 4 is on
`feature/doctor-patient-dashboards` at `05a95eb`.

## Restore the classifier

Use the Python 3.13 dependencies and BioViL-T download instructions in the
[Post-hoc README](../posthoc/README.md). Obtain the fine-tuned checkpoint
through the approved private transfer. Its SHA-256 is
`bab206f5ccc79b30b005970ba1970c14ace5b1d4aae5dffc69ca351f32d4d976`.
The repository’s public source can be used with an independently authorized
copy of that checkpoint. [PhysioNet derived project guidance](https://physionet.org/about/publish/#derived-projects)

From `posthoc/`, install the authorized checkpoint and run a local test.
Use a new destination for the prediction.

```bash
python install_checkpoint.py /path/to/authorized/fine_tuned.pt
python predict.py examples/synthetic-xray.png --device cpu --finding cardiomegaly --output prediction.json
```

The integrated CUDA worker uses the existing cluster layout. It expects
`fine_tuned.pt`, `calibration.json`, and `test_aggregates.json` in
`/home/coder/project/medlumina_runs/`. The two JSON files are also available
in `posthoc/medlumina_runs/`. The worker verifies that the checkpoint,
calibration and held-out aggregate artifact match before serving requests.
Restore only into an empty target workspace or compare the hashes of
existing files before making changes.

## Restore the integrated workspace

- Use Node 22 and `npm ci` for the frontend. Keep the CUDA and Module 4 Python
  environments separate. The verified versions were Python 3.13.5 for
  the CUDA worker and Python 3.11.8 for Module 4.
- The cluster launcher uses the model environment in
  `/home/coder/project/.venv/` and the Module 4 environment in the sibling
  `MedLumina_Original_RAG_Integration/.venv/`. The CUDA worker uses
  [its HTTP service requirements](../backend/live/requirements.txt) and the
  [Post-hoc requirements](../posthoc/requirements.txt).
- For Module 4, use the [verified Linux dependency lock](../backend/module4/requirements-verified-linux.txt).
  The verified environment used the CPU build of PyTorch 2.3.1. Populate its
  configured offline Hugging Face cache with
  `intfloat/multilingual-e5-small` and `cross-encoder/ms-marco-MiniLM-L-6-v2`.
  Tesseract is used for local scanned report OCR.
- Follow the [private cluster launch instructions](../README.md) to build
  and start the three existing services. For a fresh deployment let the
  launcher create its private local model token, encryption key, and runtime
  state in `.runtime/`. Existing user records and encryption keys require a
  separate institutional backup and restore process.
- Hosted Q&A uses `.runtime/hosted-rag.env` with owner-only permissions.
  Configure `MEDGEMMA_API_URL`, `MEDGEMMA_API_TOKEN`, and `GEMINI_API_KEY`
  through the approved private channel. Leave
  `MEDLUMINA_APPROVED_HOSTED_PROCESSING=0` until the approved providers
  and bearer-token checks are ready.
