# TraceQ Development & CLI Reference

Complete command-line, dataset, evaluation, database, identity, and demo reference for developers and operators. For a high-level overview see [`README.md`](../README.md); for the end-to-end conceptual walkthrough (Indonesian) see [`docs/system-walkthrough.md`](system-walkthrough.md).

## 1. Local Setup & Quality Checks

Install pre-commit hooks (ruff, gitleaks, denylist, and held-out hook tests):

```sh
pip install pre-commit
pre-commit install
```

Run tests, typechecks, and architectural boundary checks:

```sh
uv sync && uv run pytest
uv run pyright
uv run lint-imports
```

The denylist blocks real equipment vendor names (`denylist/public.txt`) and private terms kept in a gitignored `.denylist.local` file (CI reads them from the `DENYLIST` secret).

## 2. Dataset Rendering, Corpus Releases & Answer Keys

### Render synthetic documents

```sh
uv run python -m traceq_dataset.render world/tp201.yaml [--t0 YYYY-MM-DD] [--seed N] [--out dist]
```

Paper documents (`scan:` in world data) are written only as their scan. Output goes to `dist/` (gitignored) with the corpus `manifest.json`; the corpus is published as a GitHub Release asset, never committed.

### Corpus releases

The eval corpus (`TP-201` and the held-out Equipment, T0 `2026-06-01`, seed `0`) is published as a GitHub Release asset per dataset version, built in a container with pinned versions (`docker/corpus.Dockerfile`: base image by digest, libraries by `uv.lock`; `tests/test_corpus_recipe.py` checks it renders every Equipment with an answer key):

- **Release `0.2.0`** adds the held-out `PW-001` to `TP-201` and `TP-202`; its manifest is `recordings/corpus-0.2.0/manifest.json`, whose `TP-201` and `TP-202` entries equal those of `0.1.1`.
- **Release `0.1.1`** (`TP-201` and the held-out `TP-202` slice) stays **frozen** (items not reviewed by a practitioner are listed in [`DATASHEET.md`](../DATASHEET.md)); both baselines (`baselines/TP-201.json`, `baselines/TP-202.json`) are taken on it, and `TP-201` and `TP-202` render to bytes identical to it in `0.2.0` (`tests/test_corpus_bytes.py`).
- **Release `0.1.0`** is an earlier pre-release, not frozen.

Fetch and verify a release:

```sh
gh release download corpus-v0.2.0 --repo gedeyandi123/traceq --pattern 'corpus-0.2.0.tar.gz*'
sha256sum -c corpus-0.2.0.tar.gz.sha256
tar -xzf corpus-0.2.0.tar.gz
```

*(Until `0.2.0` is published, use `0.1.1` with the same commands.)* Pass `t0-2026-06-01/` to `traceq run` and check files against its `manifest.json` (SHA-256). The release bytes are canonical (extraction cache keys use them).

To rebuild and pack a release archive:

```sh
docker build -f docker/corpus.Dockerfile -t traceq-corpus .
docker run --rm -v "$PWD/out:/out" traceq-corpus
uv run python scripts/pack_release.py out corpus-0.2.0.tar.gz
```

`pack_release.py` produces a deterministic GNU tar stream (POSIX-sorted members, fixed time, owner, and modes; gzip without name or timestamp) plus its `.sha256`.

### Answer keys

```sh
uv run python -m traceq_dataset.answer_key world/tp201.yaml [--check]
```

Derives `answer_key/TP-201/*.yaml` from world data and the eval corpus. Never edit answer keys by hand; regenerate them after changing world data or the renderer (`--check` and tests fail on a stale key).

### Review Package (`TP-201-OQ-draft`)

A site OQ Protocol Draft for `TP-201` (`OQ-TP201`, Indonesian, written against `URS-TP201` rev 1) beside the frozen corpus release `0.1.1`, which it references by version and manifest SHA-256 without altering it (design §11, spec `#196` for `0.1.0`, epic `#375` for `0.2.0`).

```sh
uv run python -m traceq_dataset.review_package world/tp201-oq-draft.yaml [--check] [--release dist]
uv run python scripts/pack_release.py dist TP-201-OQ-draft-0.1.0.tar.gz TP-201-OQ-draft
```

Fetch the pre-release:

```sh
gh release download tp201-oq-draft-v0.1.0 --repo gedeyandi123/traceq --pattern 'TP-201-OQ-draft-0.1.0.tar.gz*'
sha256sum -c TP-201-OQ-draft-0.1.0.tar.gz.sha256
```

## 3. Running the Pipeline (`traceq run`)

```sh
uv run traceq run dist/t0-2026-06-01 [--equipment TP-201] [--out runs] [--recordings recordings] [--llm cloud|pabrik|no-llm]
```

### Outputs written to `runs/<run_id>/`

- `submission.json` — scored submission payload
- `matrix.json` — Coverage class, reason, and cited Evidence per requirement
- `findings.json` — deterministic Check Findings and advisory AI Findings
- `drafts.json` — drafted IQ/OQ Test Steps as Proposals pending review (Acceptance Criterion populated only from verified citations; otherwise empty and flagged `"to be set by a human"`)
- `completeness.json` — deterministic URS completeness check (missed printed requirement numbers and unquoted URS text; no LLM)
- `run.json` — settings, model, prompt hashes, tokens, cost in USD, claims dropped by the citation check, per-document ingest timing & peak RAM, and wall-clock duration

### Document ingest & caching

Born-digital PDFs are read with **Docling** on the CPU (models download from Hugging Face on first use), spreadsheets with **openpyxl**, and scans with the local OCR model **PP-OCRv6 small** via **RapidOCR 3.10.0** (`uv sync --extra ocr`). Ingest output is cached in `<recordings>/ingest` by document hash and reader version so replays run neither Docling nor OCR.

### LLM modes

| Mode | Flag | Behavior |
|---|---|---|
| **Replay (default)** | `--recordings <dir>` | Replays recorded LLM calls; sends nothing (`$0`) |
| **Mode Cloud (live)** | `--llm cloud --live` | Sends unrecorded calls to Claude via Batch API (`ANTHROPIC_API_KEY`); refuses before sending if estimate exceeds `--max-usd` (default `1`) |
| **Mode Pabrik (live)** | `--llm pabrik --live --equipment TAG` | Sends one call at a time to an OpenAI-compatible endpoint (`TRACEQ_PABRIK_API_KEY`, default `aisingapore/Qwen-SEA-LION-v4.5-27B-IT`, configurable via `--base-url`, `--model`, `--thinking-param`, `--max-live-calls`, `--deadline-minutes`). Resumes on re-run. `traceq serve` and uploads stay Mode Cloud only |
| **No-LLM Baseline** | `--llm no-llm` | Regex/keyword baseline from ingest cache (`no-llm-v1`, `$0`; refused with `--live` or `--review-package`, exit 2). Never used by demo or `traceq serve` |

Additional options:
- `--no-vendor-reuse`: drafts a Test Step for every requirement instead of only uncovered ones (eval runs keep the default).
- `--review-package <dir> --package-recordings <dir>`: replays Equipment Pre-review strictly from `--recordings` (read-only) and reads the Protocol Draft one call per page (`protocol_draft`), writing `protocol_draft.json` into the run folder.

## 4. Evaluation, Promotion & Eval Screen

### Score a run

```sh
uv run python -m traceq_eval world/tp201.yaml submission.json [--out report] [--baseline baselines/TP-201.json] [--write-baseline]
```

Exits `1` when a gate fails. For Review Package runs, pass `--package world/tp201-oq-draft.yaml [--draft-rev N]` (ratcheted against `baselines/TP-201-OQ-draft.json` for `0.2.0` or `baselines/TP-201-OQ-draft-0.1.0.json` for `0.1.0`).

### Promote a live run

```sh
uv run python -m traceq_eval promote runs/<run_id> --recordings recordings/haiku-rN [--baseline]
```

Replays the run from recordings, refuses (exit 2) unless replay sends zero live calls and reproduces calls, tokens, cost, and submission, then writes `report-<tag>.json`, `run-<tag>.json`, and (if gates pass with `--baseline`) `baselines/<tag>.json`.

### Eval screen (read-only score viewer)

```sh
uv run python -m traceq_eval.screen serve [--runs runs] [--port 8001]
```

Serves headline `k/n` rates, split (`dev` vs `held-out`), gate verdict, and cost per scored run. The web UI reads it at `TRACEQ_EVAL_URL` (default `http://127.0.0.1:8001`).

### Held-out isolation (agents)

Commands touching held-out Equipment (`TP-202`, `PW-001`) must run through:

```sh
bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>
```

Output is written to `heldout-out/<TAG>/<UTC timestamp>.log` (gitignored); only exit code and log path are printed. Guarded by `.claude/hooks/heldout-bash.mjs` (`node .claude/hooks/heldout-bash.test.mjs`).

## 5. API Server, Web UI, Database & Identity

### API server (`traceq serve`)

```sh
uv run traceq serve [--runs runs] [--corpus dist/t0-2026-06-01] [--issuer URL --database URL --audience traceq --role-claim roles]
```

Without `--issuer` and `--database`, serves read-only run endpoints (never reads scorer reports). With both, enables all authenticated PostgreSQL-backed routes (imports, decisions, drafts, review rounds, pre-review & qualification PDF exports, protocols, executions, deviations, equipment registry, and `/audit`). Upload size/page caps, worker OS resource limits, and rate-limiter settings are configurable via `--upload-max-mb`, `--upload-max-pages`, `--upload-vault-max-*`, `--upload-worker-max-*`, `--upload-worker-threads`, `--upload-rate-limit-requests`, and `--upload-rate-limit-window-seconds` (see [`docs/pilot-readiness.md`](pilot-readiness.md) items 11–12).

### Web UI (`web/`)

```sh
cd web && npm ci
npm run build && npm start   # production mode (recommended for demos)
# or: npm run dev            # development mode
```

Set `TRACEQ_API_URL` (default `http://127.0.0.1:8000`) and `TRACEQ_PUBLIC_URL` (e.g. `http://127.0.0.1:3000`). After any API schema change, regenerate both OpenAPI clients and commit them (`tests/test_api.py` and `tests/test_eval_screen.py` fail on drift):

```sh
cd web && npm run openapi && npm run generate
npm run typecheck && npm test
```

### PostgreSQL 17 & roles

```sh
docker compose up -d postgres
```

Starts Postgres 17 on `127.0.0.1:5432` (local demo credentials `postgres`/`postgres`). Two roles are created idempotently by `src/traceq/db/roles.sql`:
- `traceq_owner`: owns the schema and runs Alembic migrations (`traceq.db.upgrade`).
- `traceq_app`: application runtime role (`SELECT`/`INSERT` only on append-only tables `audit_trail`, `proposal_decisions`, `electronic_signatures`; triggers refuse `UPDATE`, `DELETE`, and `TRUNCATE` to every role).
- `traceq_worker`: isolated role for draft upload worker subprocesses.

*(Known limit: ADR 0007 phase 3 hash chain is not built yet, so the trail resists the application, not a database superuser/DBA.)*

Database tests create a temporary database per session via `TRACEQ_TEST_ADMIN_URL` (default `postgresql+psycopg://postgres:postgres@127.0.0.1:5432/postgres`) and drop it afterwards.

### OIDC Identity & Demo Issuer

`traceq.identity` verifies standard OIDC bearer tokens (JWKS signature via discovery, `iss`, `aud`, `exp`, `sub`) and extracts roles from `TRACEQ_ROLE_CLAIM` (`roles` by default, `realm_access.roles` for Keycloak):
- `qualification-decider` (`ayu`, `bima`)
- `qualification-executor` (`ayu`, `bima`)
- `qualification-approver` (`dewi`)
- `qualification-witness` (`eko`)
- Read-only (`citra`, no roles)

Local demo issuer (`http://127.0.0.1:9000` only, synthetic personas without passwords — never for production):

```sh
uv run traceq demo-issuer [--port 9000] [--audience traceq]
```

The Next.js `/signin` route stores tokens in `httpOnly` cookies (never client-side JS). For Keycloak 26 OIDC + Electronic Signature re-authentication (`--idp keycloak`), see [`docs/demo-runbook.md`](demo-runbook.md) §15.

## 6. Demo Orchestrator (`scripts/demo.py`)

```sh
uv run python scripts/demo.py CORPUS_DIR --recordings RECORDINGS_DIR [--empty] [--idp demo|keycloak] [--no-compose]
```

- Verifies every `TP-201` document against `manifest.json` SHA-256 and ingest cache before touching the database.
- Starts Postgres (unless `--no-compose`), resets the `traceq` database, applies migrations, replays `TP-201` into `runs-demo/` (`$0` live cost), starts the issuer and API, and imports the run as `ayu`.
- `--empty`: starts with an empty database so you can walk through Equipment registration, Vault upload / synthetic preset loading, and `Jalankan Analisis`.
- `--upload-drafts --package-recordings recordings/haiku-oq-draft-r8`: enables `$0` replay draft PDF uploads (`OQ-TP201_rev0.pdf` → `rev1.pdf`).
- `--review-package <dir> --package-recordings <dir>`: pre-loads a Review Package at start.
- `--idp keycloak`: starts Keycloak 26.8.2 (`compose.yaml` profile `keycloak`, realm `traceq`, demo password `demo`).

Full step-by-step rehearsal cases (`K1–K87`), known errors in `haiku-r11`, and recovery procedures live in [`docs/demo-runbook.md`](demo-runbook.md).

## 7. Git & PR Workflow

Short prefixed branches (`feat/`, `fix/`, `docs/`, `chore/`, `test/`, `refactor/`), [Conventional Commits](https://www.conventionalcommits.org/), and squash-merge via PR. See [`AGENTS.md`](../AGENTS.md) for the full agent & verification protocol.
