# medlumina-ai-explanation-platform

The [system backup and restore guide](docs/system-backup.md) identifies the
integrated source, portable Post-hoc package, dependency locks, synthetic
test input and the expected checkpoint.

## Full Post-hoc and original Module 4 integration

The private [full account workspace](https://midl.comsats.edu.pk/student03/proxy/3004/) uses the existing MedLumina UI. It accepts normal account registration, uploads, and typed questions. The model process on loopback port 8092 loads the original trained checkpoint and calibration. The original Module 4 process on loopback port 8004 uses its own private SQLite records, Chroma index, and encryption key. It indexes evidence from the authenticated model case and updates the index after verified doctor corrections. The storage under `.runtime/` is separate from the stable workspace and the fixed-fixture preview.

Build and run from this checkout with the existing Node, model, and Module 4 environments:

```bash
bash backend/complete/start-full-rag.sh build
bash backend/complete/start-full-rag.sh workspace
bash backend/complete/start-full-rag.sh model
bash backend/complete/start-full-rag.sh frontend
```

Run the final three commands in separate terminals. Use the institution's existing workspace authentication to access port 3004. `bash backend/complete/start-full-rag.sh test` runs the local synthetic API regression, including CUDA inference, protected DICOM persistence, scanned/PDF transcription, review approval, and corrected Chroma evidence.

Uploads, analysis, local OCR, reports, and records stay on the cluster. The full workspace activates hosted Gemini and MedGemma only when the operator sets `MEDLUMINA_APPROVED_HOSTED_PROCESSING=1`, provides a Gemini key approved for this use, and configures `MEDGEMMA_API_URL` and `MEDGEMMA_API_TOKEN` for an approved HTTPS endpoint that enforces bearer authentication. Startup uses a non-sensitive prompt to verify that the endpoint rejects unauthenticated generation and accepts authenticated generation. Without these conditions, the UI reports that hosted Q&A is paused. External PubMed/OpenFDA requests require separate approval through `MEDLUMINA_APPROVED_PUBLIC_KB`. The existing synthetic preview on port 3003 can continue to use the approved demonstration configuration.

This is a [Next.js](https://nextjs.org) project bootstrapped with [v0](https://v0.app).

## Built with v0

This repository is linked to a [v0](https://v0.app) project. You can continue developing by visiting the link below -- start new chats to make changes, and v0 will push commits directly to this repo. Every merge to `main` will automatically deploy.

[Continue working on v0 →](https://v0.app/chat/projects/prj_YmHIEuywYbSIx3B96ypl9nYC6Hft)

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

## Learn More

To learn more, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.
- [v0 Documentation](https://v0.app/docs) - learn about v0 and how to use it.

## Private GPU demonstration

Run this checkout directly under the existing MedLumina model workspace. The
service uses the workspace's PyTorch environment, cached BioViL-T, and locked
checkpoint, calibration, and aggregate files. It will fail startup if the model,
calibration, or evaluation artifacts are incompatible or CUDA is unavailable.

```bash
cd /home/coder/project/medlumina-ai-explanation-platform
export PATH="/home/coder/.local/medlumina-node/bin:$PATH"
export NEXT_TELEMETRY_DISABLED=1
/home/coder/project/.venv/bin/python -m pip install -r backend/live/requirements.txt
npm ci
npm run build
bash backend/live/start.sh
```

Running the launcher again reuses a healthy local instance. If a local port
is occupied and readiness cannot be verified, the launcher reports the port.

In a second terminal on the GPU host, check readiness with
`curl -fsS http://127.0.0.1:3000/api/health`. The ready response reports CUDA,
13 model outputs, and 5 supported findings. Use `http://127.0.0.1:3000` in an
authorized browser on that host. With approved VS Code Remote SSH, forward
**port 3000 only** as a **Private** port. Open the local HTTP forwarding address in
the approved browser. Use an institution-approved viewing setup and only
authorized demo inputs. This launcher uses loopback and runs independently of
the hosted demo configuration.

The launcher binds both services to loopback and keeps its bearer token
outside this checkout. Proxy requests are same-origin. The backend keeps up
to 16 image analyses in memory for 30 minutes. Starting a new session removes
the previous case when the backend is reachable. Stopping the launcher stops
both services and clears their in-memory state.

### Private API

The browser uses same-origin endpoints under `/api/`. The loopback backend
uses the same operations without that prefix. Requests to the backend require
its server-side bearer token.

| Request | Result |
| --- | --- |
| `GET /health` | CUDA model readiness and finding counts |
| `GET /performance` | Checkpoint-matched aggregate held-out metrics |
| `POST /analyze` | Image bytes as `application/octet-stream`, up to 20 MiB. Returns the case, 13 statuses, supported probabilities, prompt similarities, patient summary, and aligned preview |
| `POST /explain` | JSON with `case_id`, `finding`, `method` (`classifier` or `phrase`), `polarity`, and optional `verify`. Returns the aligned overlay, attribution regions, and optional deletion comparison |
| `POST /summarize-report` | JSON with operator-supplied `report`. Returns recognized terms, their plain-language meanings, and report excerpts |
| `POST /ask` | JSON with `question`, optional `case_id`, supplied `report`, `medicines`, and `detailed`. Returns a deterministic answer grounded in that input |
| `POST /forget` | JSON with `case_id`. Releases the case |

Calibrated estimates use the original per-finding thresholds. Scores describe
agreement with report-derived labels. The frozen image and prompt models
provide similarity and phrase grounding. Classifier heatmaps use the active
supervised head and are attribution views. This demo has no verified medicine
reference or authorized connections for external LLMs, OCR, or visit history.

## Hosted demo on the existing Vercel project

The browser calls the same Next.js API routes. The deployed routes send
requests over HTTPS to an approved cluster gateway. The existing FastAPI
service and checkpoint stay on the GPU host. Use this deployment with approved,
non-sensitive demo images and text only. The sign-in form uses a shared demo
code, an eight-hour browser session, and case references scoped to that session.
The fictional sample remains available without a code.

### Cluster administrator handoff

- Provide the approved machine-to-machine HTTPS base URL, including any path
  prefix, and confirm that the existing Vercel project's functions may reach
  it. If the cluster requires source IP allowlisting, provide the firewall
  requirements so the Vercel project owner can configure compatible egress.
- Route the operations in the private API table to the existing inference
  service on port 8090. It listens on `127.0.0.1`, so the upstream connection
  must originate in the service's network namespace or use an approved
  cluster transport. Keep the raw service on loopback. The gateway must
  preserve the request method, content type and length, bearer authorization,
  and JSON response. Use a certificate trusted by the Vercel Node.js runtime
  and allow up to 40 seconds for inference requests.
- Coordinate the server-to-server bearer secret with the backend operator and
  Vercel project owner using the institution's secret-sharing process. Confirm
  that the GPU service and HTTPS route will be available during the demo, and
  that gateway logs exclude authorization headers and request/response bodies.
- Confirm which demo images and text may pass through Vercel. Use these inputs
  for the hosted acceptance test.

### Configure, verify, and release

In the existing Vercel project's **Settings → Environment Variables**, add the
values from the table for the integration branch's Preview environment. Add
them to Production after the preview passes. Store the bearer token and demo
code as sensitive variables and give the demo code to approved viewers through
a separate channel. Environment changes take effect on the next deployment.

| Server variable | Value |
| --- | --- |
| `MEDLUMINA_API_URL` | Approved HTTPS base URL, optionally including a path prefix. |
| `MEDLUMINA_PRIVATE_TOKEN` | The bearer secret accepted by the cluster service. |
| `MEDLUMINA_DEMO_ACCESS_CODE` | Separate random value, for example the output of `openssl rand -hex 32`. |

Vercel uses the Next.js Node runtime for these routes. Hosted uploads default
to 4 MiB to fit the standard function payload limit. To enable uploads up to
20 MiB, use Vercel's [large request body beta](https://vercel.com/changelog/vercel-functions-now-support-request-bodies-up-to-20mib),
including its 4 GB function memory requirement and
`VERCEL_SUPPORT_LARGE_REQUEST_BODY=1`. The host advertises the configured
upload limit to the existing UI. Cluster-only usage still accepts 20 MiB.

1. Deploy `medlumina-live-integration` as a preview in the existing project.
   Confirm `GET /api/health` requires demo access before sign-in.
2. Open **Analyze my X-ray**, enter the demo code, and choose **X-ray Only**.
   Confirm readiness, then analyze an approved demo image and check the
   patient summary, calibrated probabilities, abstentions and prompt scores.
3. Open **Visual Explanation** and verify that classifier attribution and
   phrase grounding align with the preview. Check positive attribution with
   the deletion comparison, the held-out performance panel, and a grounded
   Q&A answer. Repeat with approved report text in **X-ray + Doctor’s Report**.
4. Release the verified changes through the existing project's production
   Git branch. Confirm sign-in and the workflow at
   [the existing MedLumina URL](https://medlumina-ai-explanation-platform-chi.vercel.app/).

## Combined private preview

The combined branch adds the accounts and visit workflow to the live MedLumina UI. Its two loopback services use ports 3002 and 8091. The launcher uses a dedicated SQLite database and private file directory in the workspace user's local application storage. It loads the read-only fine-tuned checkpoint and calibration from the model workspace. Doctor review requires a verified doctor account and a record owned by that account. Admin provisioning uses the existing server-side account tools.

Use your approved code-server session for the preview. In a checkout directly under the model workspace, put Node.js 22 on PATH and install the combined dependencies into the isolated preview directory.

```bash
export PATH="/home/coder/.local/medlumina-node/bin:$PATH"
/home/coder/project/.venv/bin/python -m pip install --target "$HOME/.local/share/medlumina-complete/deps" -r backend/complete/requirements.txt
npm ci
bash backend/complete/start.sh build
```

Start the following commands in two separate terminals.

```bash
bash backend/complete/start.sh backend
bash backend/complete/start.sh frontend
```

The same-origin account proxy, secure path-scoped cookie, request CSRF token and independent backend bearer protect the combined workflow. The dashboard backend runs local document retrieval over saved visit data and stores conversation turns. Doctor edits replace that report's indexed excerpts. The private preview supports local text-PDF extraction. Handwritten and scanned-report OCR and MedGemma/Gemini generation require a separately authorized deployment. Use only authorized demo inputs on this preview.

From the integration checkout, run the repeatable API acceptance suite against the isolated backend.

```bash
bash backend/complete/start.sh python backend/complete/test_live_workflow.py
```

The suite creates synthetic test accounts and records in the isolated database. The dataset figure and trust outputs shown by the application come from the locked held-out aggregate file.
