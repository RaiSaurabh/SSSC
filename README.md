# PET Admit Card Portal

FastAPI application that serves a print-ready HTML admit card from pre-generated per-student JSON files. The browser handles `Print / Save as PDF`, so the server stays on a lightweight JSON + HTML path.

## What This Repo Keeps

- current FastAPI app code
- required admit-card assets:
  - `image.jpeg`
  - `UP.jpeg`
  - `sig.jpeg`
  - `static.pdf`
- local setup and generation scripts
- OpenShift deployment and benchmarking files

Generated files, debug artifacts, old sample PDFs, caches, and stale comparison helpers were removed.

## Local Run

From [/Users/sarai/Documents/codex_workspace](/Users/sarai/Documents/codex_workspace):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/init_db.py
python scripts/pre_generate_pdfs.py
uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000)

Demo candidate:
- Roll Number: `00801910`
- Date of Birth: `2000-02-16`

## Runtime Flow

1. `python scripts/init_db.py`
   Seeds or tops up the local database to `500` candidates.
2. `python scripts/pre_generate_pdfs.py`
   Pre-generates one secure JSON file per student into [pre_generated_admit_cards](/Users/sarai/Documents/codex_workspace/pre_generated_admit_cards).
3. `GET /admit-card/view`
   Renders the print-ready admit card HTML from the secure JSON file.
4. Browser `Print / Save as PDF`
   Produces the final candidate PDF on the client side.

## Key Endpoints

- `GET /`
- `GET /health`
- `GET /health/live`
- `GET /health/ready`
- `GET /metrics`
- `POST /admit-card-data`
- `GET /admit-card/view`
- `GET /candidate-photo-asset/{filename}`
- `GET /candidate-qr/{roll_number}`
- `GET /static-appendix-page/{page_number}`
- `POST /admin/generation/start`
- `GET /admin/generation/status`
- `POST /admin/load-test/start`
- `GET /admin/load-test/status`

## Current Project Structure

```text
.
├── app/
│   ├── config.py
│   ├── database.py
│   ├── main.py
│   ├── middleware.py
│   ├── models.py
│   ├── routes/
│   ├── schemas.py
│   ├── seed.py
│   ├── services/
│   ├── static/
│   └── templates/
├── openshift/
│   ├── admit-card-pvc.yaml
│   ├── app-secret.template.yaml
│   ├── benchmark-replicas.sh
│   ├── configmap.yaml
│   ├── deployment-postgres-fallback.yaml
│   ├── deployment-postgres.yaml
│   ├── generation-worker-deployment.yaml
│   ├── hpa-worker.yaml
│   ├── hpa.yaml
│   ├── load-test-pod.yaml
│   ├── postgres-deployment.yaml
│   ├── postgres-pvc.yaml
│   ├── postgres-secret.template.yaml
│   ├── postgres-service.yaml
│   ├── redeploy-from-scratch.sh
│   ├── route.yaml
│   ├── service.yaml
│   └── servicemonitor.yaml
├── pre_generated_admit_cards/
├── scripts/
│   ├── generation_worker.py
│   ├── init_db.py
│   ├── load_test.py
│   ├── peak_tps_benchmark.py
│   └── pre_generate_pdfs.py
├── Dockerfile
├── README.md
├── README_OPENSHIFT.md
├── requirements.txt
├── image.jpeg
├── UP.jpeg
├── sig.jpeg
└── static.pdf
```

## Notes

- The pre-generated files are JSON now, despite the historical script name [pre_generate_pdfs.py](/Users/sarai/Documents/codex_workspace/scripts/pre_generate_pdfs.py).
- The generated folder is intentionally kept empty in the repo except for a placeholder; generation fills it at runtime.
- The photo is served as an optimized cached asset, not embedded directly in the JSON.
- The browser UI can discourage editing, but client-side HTML is never fully tamper-proof.

## OpenShift

Use [README_OPENSHIFT.md](/Users/sarai/Documents/codex_workspace/README_OPENSHIFT.md) for deployment, generation, and load-test steps.
