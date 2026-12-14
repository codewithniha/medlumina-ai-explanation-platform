# medlumina-ai-explanation-platform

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
authorized demo inputs. The public Vercel build is sample-only after these
changes are deployed.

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
