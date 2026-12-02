# TraceQ Antigravity Workspace Guards

Follow `AGENTS.md` as the universal protocol (SSOT, ADRs, verification).
- **Native PreToolUse guards (`.agents/hooks.json`):** Enforces held-out isolation (`TP-202`, `PW-001` — wrapper-only via `bash scripts/heldout_run.sh`), secret-file blocks (`.env`, `.denylist.local`), and git safety (no push to `main`, force-push, `--no-verify`, or `git reset --hard`). Tests: `node .agents/hooks/traceq-guard.test.mjs`.
- **Windows verification:** Run `scripts/verify.ps1 -Scope python` (enforces a 2s `socketpair()` preflight for `TestClient`/`anyio` and DB tests), `git` writes, and `gh` CLI with `BypassSandbox: true`.
