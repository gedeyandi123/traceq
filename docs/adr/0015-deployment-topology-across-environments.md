# Deployment topology across four environments: hybrid native dev, uniform OCI containers, fail-closed Demo Mode isolation, and air-gapped plant readiness

Decided 5 December 2026 after a code audit and architecture grilling session across four target environments: local development (16 GB Windows), the practitioner demo (`#245`, tentative 11 December 2026), a low-budget public portfolio/staging VPS, and self-hosted on-premises plant production under CPOB / EU GMP Annex 11 & 22 ([pilot-readiness.md](../pilot-readiness.md)).

**Why a unified topology decision is needed.** TraceQ currently ships only a local Postgres/Keycloak Compose file ([compose.yaml](../../compose.yaml)), a corpus renderer Dockerfile ([docker/corpus.Dockerfile](../../docker/corpus.Dockerfile)), and environment-variable switches for Demo Mode ([web/src/auth/oidc.ts](../../web/src/auth/oidc.ts), [web/src/auth/session.ts](../../web/src/auth/session.ts)). Without an explicit deployment boundary, heavy ML dependencies (`docling`, `torch`, `torchvision`) bloat `$0` replay servers, Demo Mode can activate accidentally if `TRACEQ_OIDC_CLIENT_ID` is unset, and practitioner demo preparation risks competing with premature public VPS work.

## Decisions

1. **Hybrid pragmatic packaging.**
   - **Local development (16 GB Windows):** stays native Python (`.venv`) and Node (`web/`), using Docker Compose only for stateful infrastructure (`postgres`, optional `keycloak`). Linux parity is enforced by GitHub Actions CI rather than forcing daily Windows development into WSL2 containers.
   - **VPS Portfolio and On-Premises Plant (Linux):** share uniform OCI container images built from `docker/api.Dockerfile` (multi-target `replay` and `full`) and `docker/web.Dockerfile` (Next.js `output: "standalone"`, multi-target `production` and `demo`), guarded by a Linux CI build and smoke check so Dockerfiles never drift.

2. **Practitioner demo (`#245`, tentative 11 December 2026).**
   - Local `127.0.0.1` + Screen-Share is the primary delivery path, preserving full Keycloak OIDC + Electronic Signature re-authentication ([demo-runbook.md](../demo-runbook.md) §15) without tunnel/DNS fragility or exposing the passwordless Demo Issuer.
   - Public VPS deployment is explicitly **not** a prerequisite for `#245` or the `PW-001` cutoff (14 December 2026).

3. **Low-budget VPS portfolio and staging (`deploy/compose.vps.yaml`).**
   - Uses the lightweight `api` `replay` target, moving `docling`, `torch`, and `torchvision` into an optional `[ingest]` extra in [pyproject.toml](../../pyproject.toml) with lazy imports so `$0` replay servers run comfortably within 2 GB RAM (`--upload-budget-usd 0`, accepting only pre-recorded 0.2.0 draft revisions).
   - Keeps `demo-issuer` strictly on an internal Docker network (never exposed publicly), terminates TLS via Caddy Auto-HTTPS (reusable proxy template with On-Premises, optionally fronted by Cloudflare DNS proxy) with edge IP rate limiting, and resets Postgres to the synthetic baseline via a scheduled 6-hour cron/systemd timer (no UI reset button) with a clear notice on `/signin`.
   - Supports plug-and-play `--profile keycloak` for 4 GB RAM OIDC staging without code changes.

4. **On-premises plant production (`deploy/compose.onprem.yaml`, CPOB / EU GMP Annex 11 & 22).**
   - **Two-layer fail-closed Demo Mode isolation:** `docker/web.Dockerfile` defaults to the `production` target, which blocks `/demo/token` and `/demo/personas` and fails closed when OIDC is unconfigured (Demo Mode exists only in an explicit `demo` build target); independently, `traceq serve` rejects JWTs carrying `amr: ["demo"]` by default unless started with an explicit `--allow-demo-tokens` flag (dev/VPS only).
   - **Air-gapped OCI bundle:** distributed as hash-verified `docker save` archives (`tar.gz` + `.sha256`) bundling pre-cached Docling/RapidOCR model artifacts so runtime never fetches models from the internet, compatible with Docker or rootless Podman.
   - **TLS, IdP, and external secrets:** Caddy with internal plant CA TLS (`TRACEQ_PUBLIC_URL=https://...` enforcing `Secure` cookies and strict `Origin` checks), connected to the plant IdP ([ADR 0005](0005-oidc-with-keycloak-reference-idp.md)), with DB/OIDC/S3 credentials supplied via Docker/Podman secrets or root-owned `0600` env files outside code and CLI arguments.
   - **Worker resource isolation:** container cgroups v2 (`mem_limit`, `cpus`, `pids_limit`) complement `resource.setrlimit` in [os_limits.py](../../src/traceq/uploads/os_limits.py) for upload worker RSS containment.
   - **Off-DB audit checkpoints and backups:** external systemd timers/cron run `traceq audit export-head` and `traceq audit verify` (using read-only `traceq_auditor`) against S3 Object Lock WORM ([ADR 0007](0007-compliance-ready-audit-and-signatures.md) Phase 3), alongside separate scheduled `pg_dump` backups.
   - **Mode Pabrik readiness ([ADR 0004](0004-provider-agnostic-llm-two-modes.md)):** reserves an internal network slot for a local plant inference endpoint (vLLM OpenAI-compatible) and schedules wiring `--llm pabrik` into `traceq serve` and the upload worker after `#343b` evaluation completes.

5. **Sequencing.**
   - **Phase 0 (now):** lock this ADR and track Wave 1 / Wave 2 slices in GitHub issues with zero runtime code changes before 14 December 2026.
   - **Wave 1 (post-14 December):** fail-closed Demo Mode, `[ingest]` extra + standalone Next.js, multi-target Dockerfiles + CI check, and live VPS Portfolio deployment.
   - **Wave 2 (post-Wave 1 and `#343b`):** On-Premises Compose stack, air-gapped bundle, WORM/backup timers, and Mode Pabrik upload-worker integration.

## Consequences

- `pyproject.toml`, `web/next.config.ts`, `web/src/auth/`, `src/traceq/identity/`, and `src/traceq/app/` require no changes before `#245` and `PW-001`.
- Once Wave 1 lands, production plant images cannot fall back to passwordless demo identities even if OIDC environment variables are omitted or misconfigured.
- Keeping `docling`, `torch`, and `torchvision` in `[ingest]` keeps `uv sync` / `uv sync --extra ingest --extra ocr` intact for developers and `full` plant images while trimming `$0` replay container images by over 1 GB.
- Operational scripts (`deploy/compose.vps.yaml`, `deploy/compose.onprem.yaml`, `Caddyfile`, systemd timer templates) live in-repo under version control and follow [ADR 0001](0001-portfolio-synthetic-data-only.md) (no private plant names, hosts, or secrets).

## Considered Options

- **Full-container development on Windows 16 GB:** rejected. WSL2 + Docker Desktop bind-mount I/O and memory overhead slows daily TDD (`pytest`, `vitest`, `next build`) and risks OOM; Linux CI already enforces OS parity.
- **Native `systemd` deployment on VPS and On-Premises without application containers:** rejected. Manually pinning Python 3.13, PyTorch CPU, Docling, RapidOCR, Typst, and Node 24 across air-gapped plant hosts is brittle under GMP change control and lacks portable cgroups v2 + hash-pinned OCI artifacts.
- **Public tunnel or rushed VPS deploy before 11 December (`#245`):** rejected. Exposing Keycloak OIDC through a single tunnel breaks browser redirects (`KC_HOSTNAME`), exposing Demo Issuer without auth invites state tampering, and rushing VPS hardening risks derailing `#245` rehearsal and `PW-001`.
- **Runtime environment flag alone to disable Demo Mode in production:** rejected. Relying solely on `TRACEQ_ENV=production` fails open if an operator omits the variable; build-time separation plus API-side `amr: ["demo"]` rejection enforces fail-closed defense-in-depth.
