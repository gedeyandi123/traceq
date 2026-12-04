# TraceQ

**Traceability-led qualification workspace for pharmaceutical equipment (GMP), with AI strictly as an advisory assistant.**

TraceQ brings together equipment qualification documents — URS, VMP, SOP, VA, RA, DQ, Datasheets, FDS, FAT, SAT, and calibration/material certificates — into one workspace where every claim links directly to its cited PDF page, every AI proposal waits for a human decision, and every official GMP action is enforced by deterministic code and recorded in an append-only Audit Trail.

> **Important Scope & Regulatory Notice ([ADR 0001](docs/adr/0001-portfolio-synthetic-data-only.md), [ADR 0009](docs/adr/0009-non-critical-human-in-the-loop-under-draft-annex-22.md))**
> - **100% Synthetic Data:** All plants, vendors, equipment (`TP-201`, `TP-202`, `PW-001`), personas, and documents in this repository are fictional.
> - **Advisory AI, Not Validated (CSV):** Designed against the July 2025 draft EU GMP Annex 22 & Annex 11 and CPOB Annex 7 (*final texts pending*). TraceQ never claims regulatory compliance out of the box; see [`docs/pilot-readiness.md`](docs/pilot-readiness.md) for what a real plant deployment requires.

---

## How TraceQ Works

```mermaid
flowchart LR
    A["1. Reference Vault<br/>(URS, VMP, SOP, FAT/SAT, Certs)"] --> B["2. Analysis Pipeline<br/>(Ingest/OCR -> AI Proposals -> Citation Check)"]
    B --> C["3. Human Review<br/>(Matrix, Findings, Optional OQ Draft Rounds)"]
    C --> D["4. Protocol Assembly<br/>(Blockers -> Frozen SHA-256 -> QA Approval)"]
    D --> E["5. Field Execution<br/>(Exact Pass/Fail, Witness, Deviations, 4-Way SoD)"]
    E --> F["6. Qualification Report<br/>(Deterministic Typst PDF v3.0.0)"]
    C -.-> G["Append-Only Audit Trail (/audit)"]
    D -.-> G
    E -.-> G
    F -.-> G
```

| Stage | What Happens | Key Controls |
|---|---|---|
| **1. Inspect** | Review traceability matrix (with clickable PDF page citations), deterministic & AI pre-review findings, and optional site OQ draft rounds (`rev 0 → rev 1` diff) | Citation Check drops unquoted/low-OCR claims; *Omitted Items* tab surfaces dropped claims transparently |
| **2. Approve** | Assemble an IQ/OQ Protocol (from Matrix or Hybrid Draft), clear all blockers, submit (Preparer), and approve (QA Approver) | Frozen copy with canonical **SHA-256**, `409 pinned_behind` stale-draft protection, Separation of Duties (SoD), optional Keycloak OIDC 60s re-auth |
| **3. Execute & Report** | Record live test results, corrections (`v2`), retests, Witness confirmations, Deviations (Investigation + CAPA), and publish deterministic Qualification Report PDF (`v3.0.0`) | Exact pass/fail judged by code (no rounding), UTC calibration expiry refusal (`409`), **4-way SoD** on Deviation closure, immutable `report_exports` |
| **4. Audit Evidence** | Inspect every decision, signature, and state transition in `/audit` (display timezone WIB, DB storage UTC) | PostgreSQL `traceq_app` (`SELECT`/`INSERT` only) + `refuse_change()` triggers blocking `UPDATE`/`DELETE`/`TRUNCATE` |

---

## AI vs. Deterministic Guardrails

Why use AI at all, and where is it strictly forbidden? ([ADR 0002](docs/adr/0002-ai-advisory-only.md), [ADR 0013](docs/adr/0013-execution-results-judged-by-code-deviations-opened-by-code.md))

| Layer | Engine | Why |
|---|---|---|
| **Reading unstructured vendor & site PDFs** (`URS`, `FAT`, `SAT`, `DQ`, `OQ Draft`) | **Advisory LLM** (Mode Cloud or on-premise Mode Pabrik) | Vendor formats, layouts, terminology, and scans vary widely across equipment manufacturers; rigid parsers break |
| **Semantic evidence linking & initial test step drafting** | **Advisory LLM** | Matching technical intent across documents (e.g. URS throughput vs. SAT test step) requires language understanding |
| **Document ingest & OCR** | **Deterministic Code** (`Docling`, `openpyxl`, local `RapidOCR`) | Zero-cost, repeatable text extraction and OCR confidence scores |
| **Citation verification & coverage classification** | **Deterministic Code** (`citations.py`, `coverage.py`) | Enforces verbatim quote matching and OCR ≥ 0.9; prevents hallucinations from reaching reviewers |
| **Human decisions, Protocol freeze, Pass/Fail, Deviations, SoD, Signatures, PDFs, Audit Trail** | **Deterministic Code + Human Decisions** | Draft EU GMP Annex 22 excludes LLMs from critical GMP decisions; compliance and data integrity must be 100% deterministic |

---

## Demo

Run the full end-to-end demo locally at **`$0` live LLM cost** using recorded runs (`recordings/haiku-r11`).

### Prerequisites
- Docker Desktop (for PostgreSQL 17 and optional Keycloak 26)
- Python + [`uv`](https://docs.astral.sh/uv/) (`uv sync`)
- Node.js 24 (`cd web && npm ci`)
- Extracted synthetic corpus (`corpus-v0.1.1` or `corpus-v0.2.0` from [GitHub Releases](https://github.com/gedeyandi123/traceq/releases))

### 1. Start the Backend Stack (Postgres, Demo Issuer, API)

```sh
# Standard TP-201 demo ($0 replay)
uv run python scripts/demo.py <CORPUS_DIR>/t0-2026-06-01 --recordings recordings/haiku-r11

# Optional: empty DB start (register Equipment -> Vault -> Jalankan Analisis)
uv run python scripts/demo.py <CORPUS_DIR>/t0-2026-06-01 --recordings recordings/haiku-r11 --empty

# Optional: enable Keycloak 26 OIDC + Electronic Signature re-authentication
uv run python scripts/demo.py <CORPUS_DIR>/t0-2026-06-01 --recordings recordings/haiku-r11 --idp keycloak
```

### 2. Start the Web UI (Production Mode Recommended)

```sh
cd web
npm run build
TRACEQ_PUBLIC_URL=http://127.0.0.1:3000 npm start
```

Open **`http://127.0.0.1:3000`**, sign in at `/signin`, and explore the 5 synthetic personas:
- **Ayu** & **Bima** — Decider & Executor (`qualification-decider`, `qualification-executor`)
- **Dewi** — QA Approver (`qualification-approver`)
- **Eko** — Witness (`qualification-witness`)
- **Citra** — Read-only reviewer

*(For step-by-step rehearsal cases `K1–K84`, draft PDF uploads, and Keycloak setup, see [`docs/demo-runbook.md`](docs/demo-runbook.md).)*

---

## Architecture & Tech Stack

- **Backend (`src/traceq/`):** Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL 17, Typst (deterministic PDF reports), layered modular monolith enforced by `import-linter` and `pyright --strict` ([ADR 0008](docs/adr/0008-modular-monolith-pragmatic-ports.md)).
- **Frontend (`web/`):** Next.js 16, React, TypeScript (generated OpenAPI clients), Tailwind CSS v4, Radix UI primitives, `next-intl` (Indonesian UI), 100% self-hosted/offline ([ADR 0014](docs/adr/0014-web-ui-architecture-tailwind-v4-radix-and-design-system.md)).
- **Identity & Signatures:** Standard OIDC bearer verification (JWKS discovery) with Keycloak 26 reference realm (`compose/keycloak/`), `httpOnly` cookie BFF, and append-only `electronic_signatures` ([ADR 0005](docs/adr/0005-oidc-with-keycloak-reference-idp.md), [ADR 0007](docs/adr/0007-compliance-ready-audit-and-signatures.md)).
- **Dataset & Eval Harness (`src/traceq_dataset/`, `src/traceq_eval/`):** Isolated synthetic document generator, versioned answer keys, fabrication/recall gates, and read-only Eval Screen (`:8001`).

---

## Documentation Map

| Document | Purpose |
|---|---|
| [`docs/system-walkthrough.md`](docs/system-walkthrough.md) | **Start here (Indonesian):** Complete conceptual walkthrough, AI vs. deterministic map, 5 personas, Pipeline 1–5, Human Workflow 1–5, and rehearsal cheat sheet |
| [`docs/demo-runbook.md`](docs/demo-runbook.md) | Step-by-step demo & rehearsal runbook (`K1–K87`), known `haiku-r11` errors, Keycloak & draft upload flows |
| [`docs/review/practitioner-session-pack.md`](docs/review/practitioner-session-pack.md) | 30-minute practitioner session agenda and prepared Q&A (`J1–J6`) |
| [`docs/pilot-readiness.md`](docs/pilot-readiness.md) | Honest gap analysis of what running TraceQ at a real plant requires |
| [`docs/development-reference.md`](docs/development-reference.md) | Complete CLI, corpus release, `traceq run` (Cloud/Pabrik/No-LLM), eval/promote, DB roles, and OIDC reference |
| [`docs/adr/`](docs/adr/) | Architecture Decision Records (ADR 0001–0014) |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Visual & UX design system SSOT |
| [`GLOSSARY.md`](GLOSSARY.md) | Domain terminology |
| [`DATASHEET.md`](DATASHEET.md) & [`CHANGELOG.md`](CHANGELOG.md) | Synthetic dataset documentation (`v0.1.1` / `v0.2.0`) and release history |
| [`AGENTS.md`](AGENTS.md) | Universal engineering & verification protocol |

---

## Licence

- **Code:** [Apache-2.0](LICENSE)
- **Synthetic dataset & rendered documents:** [CC BY 4.0](LICENSE-DATA)
- **Handwriting font (`Caveat`):** [SIL Open Font License 1.1](src/traceq_dataset/fonts/OFL-Caveat.txt)
