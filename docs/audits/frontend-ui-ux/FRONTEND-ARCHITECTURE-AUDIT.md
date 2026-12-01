# Frontend Architecture & Reliability Audit (`web/`)

**Audit Date:** 2026-12-01
**Stack Baseline:** Next.js `16.4.6` (App Router, `force-dynamic`), React `19.3.1`, TypeScript `5.9.3` (`strict: true`, `noUncheckedIndexedAccess: true`), Tailwind CSS `4.3.5`, `radix-ui` `1.8.1`, `openapi-fetch` `0.17.0`, `next-intl` `4.15.1`, Vitest `5.1.0`.

---

## 1. Architectural Strengths (Keep Intact)

1. **Server-First Data Fetching with `React.cache` Deduplication:** Layout and child pages share cached per-request fetchers in `web/src/runs/fetchers.ts` without waterfall duplication or unnecessary client-side query libraries.
2. **Type-Safe OpenAPI Boundary:** `openapi-typescript` (`web/src/api/schema.ts`) + `openapi-fetch` + `strict` TypeScript with `noUncheckedIndexedAccess: true` (`tsc --noEmit` exits `0`) catches schema drift early.
3. **Strong BFF Security & OIDC Posture:** `web/src/lib/apiProxy.ts` enforces CSRF/origin validation, keeps `traceq_token` and `traceq_id_token` strictly in `httpOnly` `sameSite=lax` cookies, and `web/next.config.ts` applies strict CSP and security headers.
4. **Disciplined Bundle & Offline Posture:** Zero external font/asset CDNs (`@fontsource-variable/inter` bundled via `next/font/local`), `optimizePackageImports: ["radix-ui"]`, namespace-scoped `next-intl` payloads, and lazy-mounted `PdfCitationModal` (zero `pdfjs-dist` bloat).
5. **High Static Verification Hygiene:** `eslint src --max-warnings=0` (including `jsx-a11y` and `react-hooks`), `55` Vitest files (`548` passing tests), and `169` automated semantic colour-literal guard tests (`web/src/colour-literals.test.ts`).

---

## 2. React / Next.js Boundary & Fetching Audit

### 2.1 Server vs Client Distribution
- `94` non-test `.tsx` files: `56` `"use client"` (`59.6%`), `38` Server Components / server modules (`40.4%`).
- **Assessment:** This ratio is **appropriate** for TraceQ. The core routes are interactive triage/review workbenches (filterable tables, drawers, Radix dialogs, keyboard navigation, form state), while page shells, layouts, auth checks, and initial data loads remain Server Components. Do **not** pursue ideological RSC micro-optimization.

### 2.2 Critical Defect — Error-Status Swallowing (`401` / `5xx` → `404 Not Found`) [P0-4]
- **Evidence:**
  - `web/src/runs/fetchers.ts:22-32`: `fetchRun()` catches all errors and returns `null` regardless of whether the API returned `401 Unauthorized` (expired/revoked OIDC token, rotated signing key), `404 Not Found`, `502`/`503`, or a connection timeout.
  - `web/src/app/(run)/runs/[runId]/layout.tsx:33`: `if (!run) notFound();` turns every `401` or outage on every `/runs/[runId]/*` route into a misleading *"404 Halaman tidak ditemukan"*.
  - `fetchDecisionCountsResult`, `fetchProtocol`, `fetchExecution`, `fetchRounds`, and `fetchQualificationReport` only branch on `404` vs `"unavailable"`, never returning `"unauthorized"` on `401` — unlike `fetchEquipmentList`, `fetchEquipmentVault`, and `fetchDraftUploads`, which already return discriminated `{ kind: "ok" | "unauthorized" | "unavailable" }`.
  - `web/src/app/(home)/runs/page.tsx:25-37`: turns `401` into *"Server tidak dapat dihubungi"* (and contradicts `docs/DESIGN.md:78` which claims `/runs` is *"Unauthenticated-safe"*).
  - `MatrixPage:47`, `FindingsPage:37`, `LeftOutPage:29` call `notFound()` on API errors, and `5` `(run)` child pages contain dead unreachable `if (session === null)` guards already intercepted by `layout.tsx`.
  - `EvalView.tsx:18-22` conflates *"run has no eval score"* with *"eval API unreachable"*.
- **Fix:** Standardize all server fetchers on a shared discriminated union `FetchResult<T> = { kind: "ok"; data: T } | { kind: "unauthorized" } | { kind: "forbidden" } | { kind: "not_found" } | { kind: "unavailable"; status?: number }`. Render `SignedOutAlert` on `unauthorized`, retryable `RouteErrorView` on `unavailable`, and `notFound()` strictly on HTTP `404`.

### 2.3 Wasted Parallel `404` Requests in Layout & Draft Page
- **Evidence:**
  - `web/src/app/(run)/runs/[runId]/layout.tsx:25-31`: Fires `fetchProtocol` and `fetchExecution` on every `(run)` page load even when no Protocol exists or Protocol is not approved, producing predictable backend `404` traffic on every navigation.
  - `web/src/app/(run)/runs/[runId]/draft/page.tsx:48-50`: Fires `GET /protocol-draft` even when `run.review_package == null`.
- **Fix:** Skip `GET /protocol-draft` when `!run.review_package` immediately (client-free, 2-line fix). Longer-term, expose a lightweight stage-summary block on `GET /runs/{runId}` so `RunWorkspaceLayout` avoids speculative `404` calls for `protocol`/`execution`.

---

## 3. State Ownership & URL State Audit

| State Category | Current Owner | Assessment & Gaps |
|---|---|---|
| **Server / Async Data** | RSC + `React.cache` + `revalidatePath("/runs/[runId]", "layout")` | **Strong.** No stale duplicated Redux/Zustand stores. |
| **Mutation Lifecycle** | **Split:** Server Actions + `useActionState` (Protocol, Execution, Rounds, Report) vs Client `fetch("/api/...")` + `router.refresh()` (`EquipmentRegistryView`, `EquipmentVaultView`, `DraftUploadView`) | **Moderate Debt.** `EquipmentRegistryView` lacks dirty-form protection; `ProtocolStatusPanel` Return/Withdraw (`lines 216, 418`) use plain `<form action>` instead of `useActionState`, wiping typed `Reason for Change` on `409`/`422`. |
| **URL & Selection State** | **Inconsistent across workbenches:** Matrix (`?selected=` via `history.replaceState`), Draft (`?selected=` via `replaceState`), Protocol (`?selected=` via `replaceState`), Findings (none), Execution (none), Rounds (none) | **Gap.** `replaceState` causes browser Back to exit the route instead of closing the active drawer; filters and active tabs do not survive refresh on Matrix/Execution/Rounds; Execution lacks `?selected=` deep-linking entirely. *(Do NOT install `nuqs` unless multi-param URL sync grows significantly — native `URLSearchParams` + `pushState` suffices for 2–3 params.)* |
| **Transient Cross-Redirect State** | `sessionStorage` for Qualification Report form fields across OIDC `/api/auth/reauth` redirect | **Good**, except `ElectronicSignatureDialog.tsx:61` initializes `nowSeconds` to `signingAuth.reauthAuthTime`, causing a 1-frame flash of `"60 dtk"` on an expired reauth cookie before `useEffect` syncs `Date.now()`. |
| **Ephemeral UI / Drawer State** | Local React `useState` | **Bug:** `ExecutionView.tsx:425-475` opens `ExecutionResultDrawer` without closing `ExecutionRowDrawer`, stacking two Radix `Dialog`s at `z-50`. |

---

## 4. Component Architecture & Maintainability Debt

1. **Flat 67-File `web/src/components/` Directory & Large Monoliths:**
   - `26` files exceed `350` LOC:
     - `EquipmentVaultView.tsx`: `1,138` LOC (upload form, revision table, job polling, analysis trigger, budget display, modals all in one file).
     - `RoundsWorkbench.tsx`: `762` LOC.
     - `DraftProtocolPanels.tsx`: `655` LOC.
     - `QualificationReportWorkbench.tsx`: `650` LOC.
     - `ExecutionResultDrawer.tsx`: `621` LOC.
   - Duplicated job-polling logic exists across `EquipmentVaultView.tsx` and `DraftUploadView.tsx`.
   - **Recommendation:** Do **not** do a big-bang rewrite into Feature-Sliced Design. Incrementally split `EquipmentVaultView` when touched, extract a shared `useJobPolling` hook, and group new/refactored components into pragmatic feature folders (`components/vault/`, `components/matrix/`, `components/protocol/`, `components/execution/`).
2. **Exact Route Duplication:**
   - `web/src/app/(home)/page.tsx` and `web/src/app/(home)/equipment/page.tsx` are 78-line verbatim copies. Replace `/equipment/page.tsx` with `redirect("/")` and update `RunContextBar` to link to `/`.
3. **Client/Proxy Validation Drift:**
   - `EquipmentRegistryView.tsx:439` enforces tag length `2–32` (`{1,31}`) while `web/src/lib/apiProxy.ts:7` permits `1–64` (`{0,63}`). Share a single constant regex.
4. **Documentation Drift (`docs/DESIGN.md`):**
   - `docs/DESIGN.md:78` states `/runs` is *"Unauthenticated-safe"*, contradicting `web/src/app/(home)/runs/page.tsx:23-34` which requires `currentSession()`. Sync doc or implementation explicitly.

---

## 5. Production Edge-Case & Resilience Matrix

| Edge Case | Observed Status | Evidence & Gap |
|---|---|---|
| **Loading states** | Mostly good | `(home)/loading.tsx` shows stale copy `"Memuat daftar run..."` despite `/` being `Daftar Equipment`. |
| **Empty states** | Good | Clear `EmptyState` across Vault, Draft, Rounds, Protocol, Execution, Report; `EvalView` conflates empty vs API unreachable. |
| **No filter matches** | Partially broken | Filtering out the currently open drawer row leaves `selectedIndex = -1` → `"0 / N"` header (`MatrixTable`, `AssembledProtocolView`) or silently drops unsaved edits (`ProtocolDraftView`). |
| **Null / Zero / High-precision numbers** | **Broken (P0)** | `maximumFractionDigits: 3` rounds `0.0004` → `0` and `1.0004` → `1` (`RequiredObservedUnit`, `ExecutionRowDrawer`). |
| **Partial / Full API failure** | **Broken (P0)** | `fetchRun` masks outage as `404 Not Found`; `RunContextBar` `nextAction` marks stage `ready: true` when `badges` is `undefined`. |
| **Expired / Revoked session (`401`)** | **Broken (P0)** | Masked as `404` on `(run)` routes and as `"API unavailable"` on `/runs`; signed-out `(run)` drops deep sub-route; OIDC reauth flashes `"60 dtk"` for 1 frame if expired. |
| **Permission denied (`403`)** | Good | Role-gated controls hide/disable cleanly; `/upload` renders localized `403` `EmptyState`. |
| **Duplicate submissions** | Good | Submit buttons disable while pending (`useActionState` `isPending`). |
| **Concurrent changes (`409`)** | Partially good | Dedicated alerts for `stale_reference_run`, `pinned_behind`, `stale_draft`, `uploader_approves`; remaining conflicts fall into `71`-word catch-all `protocol.errors.conflict`, and Return/Withdraw wipe typed input. |
| **Long text / Narrow viewport (`390px`)** | Mixed | Zero page-level overflow, but `URS-TP201-001` breaks mid-ID, `AuditView` pushes row 1 to `y=825px`, and mobile RunShell has no link back to `/` or `/runs`. |
| **Independent widget isolation** | Good | `EvalView`, `LeftOutView`, and `PdfCitationModal` failures do not crash primary qualification screens (except `fetchRun` in `layout.tsx`). |
