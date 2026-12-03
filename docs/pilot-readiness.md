# Pilot readiness

Status: partial (3 December 2026). Section 5 and the new section "What changes at a real plant" state facts observed in the code at this date; sections 1, 3 and 6 wait for the practitioner session (D14, issue #245) and are not filled. This document answers "what would it take to run TraceQ at a real plant?" without running a pilot during the portfolio phase (ADR 0001). Nothing here describes a real plant.

## 1. Regulatory position

TraceQ is a non-critical, human-in-the-loop aid: the LLM drafts and the engineer decides (ADR 0002, ADR 0009). To be completed: how the plant's QA classifies the use, the intended-use statement, and what changes once the final Annex 22 and Annex 11 are published.

## 2. What stays and what changes

- **Expected to stay:** UI, backend, decision table, citation check, eval harness.
- **Measured again, likely to change:**
  - the document reader (vendor formats, scans, handwriting)
  - the prompts
  - the model (local, ADR 0004)
  - plant-specific rules, kept as configuration
  - login (the plant's identity provider, ADR 0005)
- **Large work outside the code:** a real answer key, system validation, permissions and infrastructure.

To be completed: the measurements from the public real documents (ADR 0001) and the held-out set.

## What changes at a real plant

The demo is built for local, synthetic use (ADR 0001). Each item below is a fact observed in the code, why it matters outside the demo, and the action it needs. TraceQ is designed for these changes, not validated against any of them. Paths are relative to the repository root.

1. **Demo status comes from one claim.** `is_demo` is true when the `amr` claim contains `demo` (`src/traceq/identity/tokens.py:64-66`). Token verification requires `exp`, `iss`, `aud` and `sub` and checks no `azp` (`tokens.py:142-149`). The reference realm sets no `amr` mapper (`compose/keycloak/traceq-realm.json` has no `amr` entry), so the risk applies to a plant identity provider that exposes `amr` to clients. Why it matters: such a provider could make a session look like a demo session. Action: the plant's identity provider must control `amr`, and the demo issuer must not be reachable (items 4 and 8). Whether to add an `azp` check is for the owner to decide, not part of this document.
2. **The reference realm is a demo realm.** Every account password in the Keycloak realm is `demo` (`compose/keycloak/traceq-realm.json`, five accounts, `"value": "demo"` entries from line 40), and the file configures no brute-force protection, password policy or one-time passcode. Keycloak runs as `start-dev` with an `http` hostname (`compose.yaml:26-28`). Action: use the plant's own identity provider (ADR 0005) with its own password, lockout and multi-factor policy, over TLS.
3. **Cookie settings depend on the environment.** The `Secure` attribute is automatic only when `TRACEQ_PUBLIC_URL` starts with `https://`. An explicit `TRACEQ_COOKIE_SECURE` of `true` or `false` wins, and with neither set (an unset `TRACEQ_PUBLIC_URL` included) the default is `false` (`web/src/auth/oidc.ts:18-30`). Action: deploy behind https and set `TRACEQ_PUBLIC_URL` accordingly.
4. **The demo issuer signs a token for any named persona without authentication.** `POST /demo/token` (`src/traceq/identity/issuer.py:139`) does not authenticate callers. The issuer refuses to be built for a non-loopback URL, checked once at construction (`issuer.py:32`, `issuer.py:102`). Every token it mints carries `amr: ["demo"]` (`issuer.py:153`). Action: the demo issuer must never run at a plant, and the application must not trust its keys.
5. **The ID token checks `iss`, `aud`, and `nonce`, without JWKS signature verification.** The sign-in callback decodes the ID token payload (`decodeJwtPayload` at `web/src/auth/oidc.ts`) and verifies `nonce` (`web/src/app/api/auth/callback/route.ts:107-109`) as well as `iss` and `aud` via `idTokenClaimsValid(idPayload, discovery.issuer, oidcClientId())` (`route.ts:111-113`). The reauth branch additionally verifies `idPayload.sub === tx.expectedSub` and `idPayload.iss === tx.expectedIss` (`route.ts:117-120`). The access token, the credential the API receives, is verified by the API on every call: signature through the JWKS, `exp`, `iss`, `aud` and `sub` (`src/traceq/identity/tokens.py:142-149`). The ID token is not signature-verified against the JWKS because it is fetched directly over the back-channel token endpoint (OIDC Core 3.1.3.7 allows TLS server validation to stand in for ID token signature verification); the demo uses `http`. Action: keep the token-endpoint channel on TLS in production.
6. **Unknown signing keys do not cause unbounded JWKS refetches, by library behaviour.** An unknown `kid` forces one refresh only when PyJWT's cooldown has passed, and `cooldown_duration` defaults to 30 seconds (`jwt/jwks_client.py:45`, `jwt/jwks_client.py:281-291`; PyJWT 2.15.1 is locked at `uv.lock:1907`). The protection is a property of the locked version, not of TraceQ code. Action: keep PyJWT pinned and re-check this behaviour when upgrading.
7. **The registry list is batched in SQL, with pagination deferred.** `list_equipment` (`src/traceq/registry/api.py`) uses batched SQL queries (`DISTINCT ON` + `INNER JOIN`, constant `<= 7` queries regardless of Equipment or Deviation count, supported by indexes in `src/traceq/db/migrations/versions/0033_plant_hardening_rate_limits_and_registry_indexes.py`) and `scan_runs` (`src/traceq/runs/api.py`) caches parsed `run.json` headers by bounded `(mtime_ns, size)` entries. Action: add cursor/page pagination on `GET /equipment` if a plant manages thousands of Equipment items in one registry.
8. **Demo mode mints fresh tokens from an unverified cookie.** In demo mode `consumeSignatureBearerHeaders` reads `preferred_username` from the stored token without verifying it and requests a new token for that user from `/demo/token` (`web/src/auth/session.ts:120-153`). This is by design for the demo, and it is the reason demo mode must not be switchable on at a plant. Action: the demo setting must be absent from a plant deployment, not merely off.
9. **The database superuser is written in the code.** The Compose Postgres uses `POSTGRES_PASSWORD: postgres` on a port bound to `127.0.0.1` (`compose.yaml:9-13`), and `ADMIN_URL` holds the same credentials (`src/traceq/app/demo.py:44`). Action: a plant database needs its own credentials and roles, held outside the code; the application role keeps read-and-append rights on the Audit Trail only.
10. **ADR 0007 phase 3 is built in code, with external operational dependencies.** Postgres hash-chaining, off-DB checkpoint export/verification CLI (`traceq audit export-head` / `verify`), and Periodic User-Access Review (`/audit/access-review`) are implemented (see section 5). At a real plant, detecting DBA re-chaining or DB rollback still requires provisioning least-privilege `traceq_auditor` credentials outside code (`src/traceq/db/roles.sql:19`), configuring an S3 Object Lock WORM bucket (`COMPLIANCE`/`GOVERNANCE`) with an external scheduler running `traceq audit export-head` and periodic `traceq audit verify`, and exporting a provider-agnostic IdP roster JSON (`schema_version = 1`) for periodic `/audit/access-review` reconciliation.
11. **Upload worker subprocesses enforce native OS caps, with container cgroups v2 needed for Linux RSS isolation.** Upload jobs run in isolated worker subprocesses (`src/traceq/uploads/runner.py`, `src/traceq/uploads/job_runner.py`, `src/traceq/uploads/os_limits.py`) with configurable wall-clock timeout (`2700s`), configurable upload size/page caps (`--upload-max-mb`, `--upload-max-pages`, `--upload-vault-max-*`), and native OS-level resource caps (`--upload-worker-max-*`, `--upload-worker-threads`): Win32 Job Objects (`KILL_ON_JOB_CLOSE`, `JOB_OBJECT_LIMIT_JOB_MEMORY`, `JOB_OBJECT_LIMIT_ACTIVE_PROCESS`, `JOB_OBJECT_LIMIT_JOB_TIME`) on Windows, `resource.setrlimit` (`RLIMIT_CPU`, `RLIMIT_FSIZE`, `RLIMIT_NOFILE`, opt-in `RLIMIT_AS`) on POSIX, and bounded BLAS/OpenMP/PyTorch thread env vars. Because POSIX `setrlimit` does not cap resident RSS directly without `RLIMIT_AS` (which can clash with PyTorch/OpenBLAS mmap arenas), plant Linux deployments should also enforce container or `systemd` cgroups v2 (`MemoryMax`, `CPUQuota`, `TasksMax`) as defense-in-depth before processing untrusted plant PDFs.
12. **Upload route rate limiter uses shared Postgres state, with edge throttling recommended.** Upload endpoints share an exact `clock_timestamp()` sliding-window limiter (`PostgresRateLimiter` in `src/traceq/uploads/rate_limit.py`, backed by `upload_rate_limits` and `SECURITY DEFINER` `public.check_upload_rate_limit` in `src/traceq/db/migrations/versions/0033_plant_hardening_rate_limits_and_registry_indexes.py`, failing closed with HTTP `503` on DB outage and configurable via `--upload-rate-limit-requests` / `--upload-rate-limit-window-seconds`). Action: at a real plant, pair this per-principal DB limiter with reverse-proxy or edge-gateway IP rate limiting as perimeter defense-in-depth.

## 3. Data and permission path

Written permission from the plant's QA, IT and management comes before any real document is used. Data and models stay on site, and personal data follows UU PDP. To be completed: the steps, the documents each party needs, and what may leave the plant (scores only). Who decides on a new tool, and what they require before it may be used, is not yet known (D14, `docs/review/tp201-practitioner-q16.md:96`, issue #245).

## 4. Mode Pabrik

A local model on the plant's own server (ADR 0004). To be completed: the model, hardware, RAM and time per document, and its eval scores beside Mode Cloud.

## 5. System validation

Only facts present in the code are recorded here. The validation plan itself, against the draft Annex 11 and CPOB Annex 7, is not written. TraceQ is designed for this review, not validated.

Built:

- **Append-only Audit Trail.** The application role may read and append, triggers refuse UPDATE, DELETE and TRUNCATE, and the database clock stamps each entry (`src/traceq/db/migrations/versions/0001_audit_trail.py:3-6`, `:41-65`; ADR 0007).
- **Electronic Signatures of Step 8.** Signatures are stored in an append-only table guarded by the same `refuse_change()` triggers (`src/traceq/db/migrations/versions/0018_electronic_signatures.py:11`, `:155-167`; `src/traceq/audit/signatures.py`). A signing action without fresh authentication is refused rather than recorded unsigned (`signatures.py:80-83`, `require_signing_claims` at `signatures.py:87`).
- **Segregation of duties in code** where one record names two roles, for example Deviation close (`src/traceq/execution/deviations.py:389`) and Qualification Report approval (`src/traceq/execution/reports.py:141`).
- **Audit-trail review screen (`/audit`) & hash-chain integrity check.** Read-only viewer with filters (date range in display timezone, actor, action, record type, cursor pagination), JSON/hash detail drawer (`chain_seq`, `entry_hash`, `prev_hash`), and on-demand Postgres chain-head / integrity verification (`web/src/app/(home)/audit/page.tsx`, `web/src/components/AuditView.tsx`, `web/src/components/AuditIntegrityBar.tsx`, `web/src/components/AuditDetailDrawer.tsx`, `GET /audit`, `GET /audit/integrity` at `src/traceq/audit/api.py:196-271`).
- **Hash chain over `audit_trail` (ADR 0007 Phase 3).** Trigger-computed `v1` SHA-256 chain (`chain_seq`, `prev_hash`, `entry_hash`, `hash_scheme_version`) with protected `audit_trail_chain_head` state table (`src/traceq/db/migrations/versions/0030_audit_trail_hash_chain.py:280-297`, `:502-509`), independent Python verifier (`verify_chain` at `src/traceq/audit/chain.py:149`), and transitive signature anchoring in `audit_trail.new_value` (`signature_audit_fields` at `src/traceq/audit/signatures.py:151`).
- **Off-DB chain-head checkpoints & CLI (ADR 0007 Phase 3).** `LocalCheckpointSink` (`src/traceq/audit/sinks.py:463`), SigV4 `S3ObjectLockSink` (`src/traceq/audit/sinks.py:700`), `verify_chain_with_checkpoints` (`src/traceq/audit/sinks.py:1273`), read-only `traceq_auditor` role (`src/traceq/db/roles.sql:19`), and `traceq audit export-head` / `traceq audit verify` (`src/traceq/app/cli.py:215`, `:289`). Operational note: `traceq serve` runs no background loop; an external plant scheduler must run `export-head` and `verify` against Object Lock storage to detect DBA re-chaining or DB rollback.
- **Periodic User-Access Review (`/audit/access-review`, ADR 0007 Phase 3).** Append-only `principal_role_observations` (`src/traceq/db/migrations/versions/0030_audit_trail_hash_chain.py:513-547`, `RoleObservationRecorder` at `src/traceq/audit/observations.py:122`), optional `<= 512 KB` provider-agnostic IdP roster JSON parser (`IdpRoster` at `src/traceq/access_review/roster.py:72`), SoD & activity compilation (`preview_access_review` & `issue_access_review` at `src/traceq/access_review/engine.py:246`, `:603`), `reviewed` Electronic Signatures (`src/traceq/db/migrations/versions/0031_access_review_exports_and_reviewed_signatures.py:18-85`), immutable Typst PDF (`render_access_review_pdf` at `src/traceq/reports/access_review.py:176`), HTTP APIs (`src/traceq/access_review/api.py:175`, `:202`), and Web UI (`web/src/app/(home)/audit/access-review/page.tsx`).

Note on Phase 3 boundaries: `electronic_signatures` has no independent hash chain (anchored transitively via `audit_trail.new_value`), and in-DB verification alone cannot detect DBA re-chaining without scheduled off-DB Object Lock checkpoints verified via `traceq audit verify`.

To be completed (nothing in the code to describe yet):

- supplier and SaaS oversight for Mode Cloud
- the URS and traceability of TraceQ itself
- periodic review
- model and prompt changes handled as change control (ADR 0009)

## 6. Private eval set

Built at the plant after permission. Data stays on site, the model runs locally, and plant experts set the labels. The set is organised by kind of variation (vendor, document type, scan quality), not by item of Equipment. To be completed: size, labelling effort, and how results are reported without exposing documents.

## 7. Open questions

- **D14, who decides on a new tool:** who at the plant decides on a new working tool for the team (head of department, QA, IT or management), and what is required before it may be used (`docs/review/tp201-practitioner-q16.md:96`). The answer decides sections 1, 3 and 6 and waits for the practitioner session (issue #245).
