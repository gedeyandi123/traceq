# Executive Summary — Independent Frontend UI/UX & Architecture Audit (`web/`)

**Audit Date:** 2026-12-01
**Audit Mode:** Strict read-only audit (zero application code edits, zero dependency changes, zero token changes).
**Target System:** TraceQ Web Application (`web/`, Next.js `16.4.6` / React `19.3.1` / Tailwind CSS `4.3.5` / `radix-ui` `1.8.1`).
**Evidence Basis:**
- Static analysis: `tsc --noEmit` (exit `0`), `eslint src --max-warnings=0` (exit `0`), `vitest run` (`55` test files / `548` tests passing, including `169` semantic colour-literal guard tests).
- Source & contract inspection: All `94` non-test `.tsx` files (`56` `"use client"`), `web/package-lock.json`, `web/src/app/globals.css`, `web/messages/id.json`, OpenAPI schema (`web/src/api/schema.ts`), backend domain logic (`src/traceq/`), `docs/DESIGN.md`, `GLOSSARY.md`, `docs/demo-runbook.md`, and ADRs (`0001`–`0014`).
- Live browser inspection: Headless Chrome CDP against production Next.js (`127.0.0.1:3000`) backed by `scripts/demo.py` (`dist/t0-2026-06-01`, `recordings/haiku-r10`, `TP-201-OQ-draft-0.2.0` / `haiku-oq-draft-r8`, run `20261201T154448Z-a6e4ad`) across `1440×900`, `1366×768`, `1280×800`, `1024×768`, `768×1024`, and `390×844` (`16` rendered screenshots visually inspected; dev/audit servers stopped afterward).

---

## 1. Overall Condition

TraceQ's `web/` frontend is **substantially stronger visually and architecturally than the initial suspicions imply**. The ADR 0014 foundation — Precision Clinical Slate-Teal light-only tokens (`#f4f6f8` / `#ffffff` / `#0f766e`), `@theme` with `--color-*: initial`, owned `radix-ui` primitives, bundled `@fontsource-variable/inter`, server-first `React.cache` fetchers, strict TypeScript (`strict: true`, `noUncheckedIndexedAccess: true`), CSRF-protected `httpOnly` BFF proxy, and `548` passing unit tests — is genuinely disciplined and production-oriented.

**However, the audit identified concrete, high-impact defects that directly threaten GMP data trustworthiness, domain clarity, accessibility, and operational reliability.** Crucially, these are **not** "make the UI look more modern" styling issues. They are:
1. **Regulated data-semantics bugs** where displayed values, counts, or IDs contradict backend evaluation rules or GMP guarantees.
2. **Domain-to-UI mental-model splits** (most acutely `vault_documents` vs `document_versions` showing `0` vs `16` documents for the same Equipment, dropped `site_only`/`transport_sensitive` flags, raw database strings on `/audit`, and an incomplete pre-signature `/report` view).
3. **Reliability and authentication recovery failures** (`401 Unauthorized` and `5xx` outages masquerading as `404 Not Found` across every `/runs/[runId]/*` screen).
4. **Targeted interaction, navigation, and accessibility defects** (mobile `<768px` exit dead-end, unlabeled mobile `SessionMenu` trigger, zero tooltips on `1366px` auto-collapsed icon rail, dirty-form guard bypasses producing `"0 / N"` drawer headers, and stacked execution drawers).

---

## 2. Adversarial Verdict on User's 7 Hypotheses

| # | User Hypothesis | Verdict | Evidence Summary |
|---|---|---|---|
| 1 | "UI/UX is not visually attractive enough" | **Mostly Refuted** | Live renders (`1440×900`, `1366×768`) show a crisp, calm, high-contrast clinical workbench with strong typographic hierarchy, `tabular-nums`, and fast above-the-fold scannability. **Do not re-theme or introduce decorative visuals.** |
| 2 | "Design consistency is insufficient" | **Confirmed (Structural Drift, Not Palette)** | Colour tokens have `0` violations (`169` tests), **but** `17` of `21` tables hand-roll `<table>` instead of `<DataTable>` (`4` usages) with varying paddings/borders; primary/secondary/cancel action buttons bypass `<Button>` in several drawers/panels; `RunSidebar` mixes Title Case and sentence case; `2` different signed-out UI patterns exist; `13` i18n strings still say raw `"Draft"` violating `docs/DESIGN.md` §4. |
| 3 | "Data is not represented optimally" | **Confirmed (Critical — Real GMP Data Bugs)** | Silent 3-decimal rounding (`maximumFractionDigits: 3`) contradicts exact `Decimal` backend grading and the UI's own `noRounding` promise; `isAwaitingWitness` ignores `witness_required`; crimson `Deviasi` tab prints total instead of open count; `/report` prints raw DB `retest_deviation_id` instead of `deviation_number`; Matrix drops `site_only`/`transport_sensitive`; Round 1 prints `"Diff Lintas-Ronde (vs R0)"`. |
| 4 | "Relationship between business domain and UI is weak" | **Confirmed (Selective Structural Splits)** | `Dokumen Acuan` (Vault = `0 dokumen`) vs `Dokumen & Ronde` (`Versi Dokumen` = `16`) for `TP-201`; `/audit` exposes raw snake_case DB internals with free-text filters; `/report` omits AC/observed values/CAPA before Approver signs `execution_copy_hash`; `protocol.errors.conflict` dumps a `71`-word catch-all error. |
| 5 | "Users have difficulty understanding system workflows" | **Partially Confirmed** | Desktop 8-stage sidebar and `nextAction` CTA work well overall, **but** `<768px` mobile users are stranded inside `/runs/[runId]/*` with zero link back to `/` or `/runs`; `RunContextBar` inverts breadcrumbs at `2xl:`; `nextAction` evaluates `ready: true` when badges fail to load; `Unggah draf` links unconditionally even when disabled. |
| 6 | "Users struggle to scan and understand information" | **Partially Confirmed** | Matrix & Findings are readable at `38` rows, **but** Matrix toolbar places two adjacent `"Semua"` controls (one unlabelled), `RequiredObservedUnit` summarizes `evidence[0]` even if `evidence[1]` failed, auto-collapsed `56px` rail at `1366px` has zero tooltips, `/audit` pushes row 1 to `y=825px` on mobile, and no table supports search/sort. |
| 7 | "Frontend architecture may not be sufficiently mature" | **Partially Confirmed (Solid Core, Mixed Debt)** | Strong RSC `React.cache`, typed OpenAPI, and CSRF/OIDC proxy, **but** `fetchRun` collapses `401`/`5xx` into `404 notFound()`, `/` and `/equipment` are 78-line verbatim duplicates, `web/src/components/` has `67` flat files (`EquipmentVaultView.tsx` = `1,138` LOC), mutation patterns split between BFF `fetch` and Server Actions, and `layout.tsx` fires eager `404` fetches. |

---

## 3. Quality Dimension Scorecard (0–4 Scale)

> Scale: `0` Missing/broken · `1` Poor · `2` Partially adequate · `3` Good · `4` Strong.
> **Note:** High scores on visual identity or density do **not** offset P0 data-semantics and auth-recovery defects.

| Dimension | Score | Concise Evidence-Based Assessment |
|---|---|---|
| **Domain-to-UI Alignment** | **2.0 / 4** | Strong GMP role/SoD/ADR 0007 honesty, undermined by Vault vs corpus split, dropped `site_only`/`transport_sensitive`, raw `/audit` internals, and `/report` omitting AC/observed/CAPA. |
| **Information Architecture** | **2.0 / 4** | Clear 8-stage desktop rail, weakened by mobile `<768px` exit dead-end, duplicate `/` & `/equipment` routes, inverted `2xl:` breadcrumb, and 3× `DraftUploadView` entry points. |
| **Workflow Clarity** | **2.5 / 4** | Good checklists and `ElectronicSignatureDialog`, weakened by `71`-word conflict catch-all, false-ready `nextAction`, dead `Unggah draf` links, and stacked execution drawers. |
| **Visual Consistency** | **3.0 / 4** | Crisp Slate-Teal tokens (`0` colour-literal violations, `0` `text-[10px]`), degraded by `17` hand-rolled tables, drifted action buttons, mixed sidebar casing, and `2` signed-out patterns. |
| **Information Density** | **3.5 / 4** | Well-calibrated clinical density for GMP review; rows appear cleanly above the fold (`y=232px` on Matrix at `1366×768`). |
| **Data Correctness & Presentation** | **1.5 / 4** | **Highest-risk area:** silent 3-decimal rounding vs exact `Decimal` grading, `isAwaitingWitness` bug, crimson total-vs-open deviation mismatch, raw `retest_deviation_id`, `vs R0` phantom diff, `evidence[0]` bias. |
| **Table & Chart Quality** | **2.0 / 4** | Semantic HTML tables with `tabular-nums`, but `17/21` bypass `<DataTable>`, `<DataTable>` hover skips `<th scope="row">`, and zero search/sort on Equipment/Runs/Matrix. |
| **Interaction Quality** | **2.0 / 4** | Good `J`/`K` shortcuts & `useActionState` on most forms, but dirty-guard bypasses on filter change, `"0 / N"` drawer nav bug, wiped Return/Withdraw reasons, and `replaceState` breaking Back navigation. |
| **Accessibility** | **2.5 / 4** | `0` `jsx-a11y` warnings, strong input contrast (`--color-input-border`), focus restoration, reduced-motion CSS — offset by unlabeled mobile `SessionMenu` (WCAG 4.1.2), `1366px` tooltip-less icon rail, `/protocol` `H1→H3→H2`, and unframed signed-out `(run)` page. |
| **Responsive Behavior** | **2.5 / 4** | `0px` horizontal overflow across `1440`–`390px`, but `<768px` RunShell strands users, Matrix IDs wrap mid-token, and `/audit` row 1 starts at `y=825px`. |
| **Frontend Architecture** | **3.0 / 4** | Clean RSC `React.cache` deduplication, strict TS, typed OpenAPI, strong CSRF/OIDC proxy; main debt is error-status swallowing in `fetchers.ts` and monolithic components. |
| **Performance** | **3.0 / 4** | Fast production SSR, scoped `next-intl`, lazy `PdfCitationModal`, lean bundle; minor wasted `404` requests in `RunWorkspaceLayout` and `draft/page.tsx`. |
| **Reliability** | **2.0 / 4** | `401`/outage → `404` masking in `RunWorkspaceLayout`, `401` → `"unavailable"` across 6 fetchers + `/runs`, reauth countdown initial-paint flash, and `EvalView` conflating unscored vs unreachable. |
| **Maintainability** | **2.5 / 4** | Strict TS + ESLint 0-warning + `548` unit tests are strong; `17` duplicated table markups, `1,138`-LOC `EquipmentVaultView`, `13` stale `"Draft"` strings, and `DESIGN.md` drift on `/runs` add friction. |

---

## 4. Most Consequential Defects (Fix First)

1. **[P0-1] Silent 3-decimal rounding (`RequiredObservedUnit.tsx:13`, `ExecutionRowDrawer.tsx:30`):** Hardcoded `maximumFractionDigits: 3` contradicts exact `Decimal` backend evaluation (`src/traceq/execution/results.py:491-542`) AND the UI's own GMP notice (`execution.limits.noRounding`).
2. **[P0-2] `isAwaitingWitness` ignores `witness_required` (`ExecutionRowsTable.tsx:23-29`):** Directly contradicts `CompletionChecklistPanel` (`src/traceq/execution/completion.py:124`) on the same screen.
3. **[P0-3] Raw Postgres `deviations.id` rendered instead of `deviation_number` (`QualificationReportWorkbench.tsx:541`) + live-before-frozen row precedence (`lines 139-145`):** Breaks traceability on the Approver's regulated Qualification Report screen.
4. **[P0-4] `401 Unauthorized` & `5xx` outages masked as `404 Not Found` (`web/src/runs/fetchers.ts:22-152`, `layout.tsx:21-33`, `runs/page.tsx:25-37`):** Revoked tokens or backend restarts send users to *"Halaman tidak ditemukan"* and drop deep sub-routes on re-login.
5. **[P1-1 through P1-9] High-impact domain, a11y, and workflow defects:**
   - Vault (`0`) vs `document_versions` (`16`) mental-model split (`EquipmentVaultView` vs `RoundsWorkbench`).
   - Crimson `Deviasi` tab displaying total instead of open deviations (`ExecutionView.tsx:343-351`).
   - Dropped `site_only` and `transport_sensitive` GMP flags on Matrix (`MatrixTable`/`MatrixDrawer`).
   - Approver `/report` lacking AC, observed values, instruments, and Investigation/CAPA preview.
   - Mobile `<768px` navigation dead-end + unlabeled `SessionMenu` trigger (WCAG 4.1.2) + `1366px` tooltip-less icon rail.
   - Dirty-form guard bypasses on filter change (producing `"0 / N"` drawer nav), wiped Return/Withdraw reasons, and stacked execution drawers.
   - Raw snake_case DB internals & free-text filters on `/audit`.

---

## 5. Root-Cause Patterns

1. **Feature-increment drift without cross-cutting sync:** Newer capabilities (Step 6/7 `witness_required`, `site_only`/`transport_sensitive`, `deviation_number`, `v3.0.0` PDF content, `SignedOutAlert`) were added to backend or newer screens without back-porting to earlier Step 5b/Matrix/Report/layout code.
2. **Untyped/collapsed error contracts in server fetchers:** `fetchRun` and `6` run fetchers collapse HTTP `401`/`5xx`/network failures into `null` or `"unavailable"`, erasing auth recovery semantics that `fetchEquipmentList` already handles cleanly.
3. **Partial primitive governance:** Colour tokens are enforced by automated tests (`colour-literals.test.ts`), so colour consistency is `100%`. Tables (`<DataTable>`), action buttons (`<Button>`), and i18n terminology (`"Draft"` vs `"Sedang Disusun"`) lack equivalent structural guardrails, so drift accumulated quietly.
4. **Domain storage vs user mental model:** Backend storage distinctions (`vault_documents` vs `document_versions`, `audit_trail.record_type`/`action`) leaked directly into UI routes and tables without a user-facing translation layer.

---

## 6. What Should NOT Be Changed

- **Do NOT replace the technology stack** (Next.js `16.4.6`, React `19.3.1`, Tailwind CSS `4.3.5`, owned `radix-ui` `1.8.1`, `lucide-react`, `next-intl`, `openapi-fetch`).
- **Do NOT add TanStack Table, AG Grid, Recharts/ECharts, TanStack Query, `nuqs`, MUI, `pdfjs-dist`, or Storybook:** Current dataset sizes (~10–50 URS/steps), absence of analytical charts, clean `<iframe>` PDF citation modal, and server-first `React.cache` architecture do not justify their bundle, license, or maintenance overhead.
- **Do NOT re-theme, add dark mode, or loosen visual density:** ADR 0014's Precision Clinical Slate-Teal aesthetic and `colour-literals.test.ts` guardrails are strengths, not liabilities.
- **Do NOT force semantic row-trigger `<button>`s, filter pills, or close icons into `<Button>`:** Consolidate only genuine duplicated primary/secondary/cancel action buttons.
- **Do NOT alter neutral `SignatureBadge` ("Hash cocok") or ADR 0007 honesty disclaimers:** These are deliberate regulatory safety invariants.

---

## 7. Unresolved Questions & Verification Limitations

### Product / Domain Clarifications Required Before Phase 1
1. **Vault vs Corpus Documents:** For Equipment initialized via CLI/corpus import (`vault_document_count === 0` while `document_versions > 0`), should `EquipmentVaultView` show a read-only imported corpus provenance banner + back-to-run link, or should corpus imports also register Vault references?
2. **Approver `/report` Preview Depth:** Should `/report` render per-step AC, observed values, instruments, and Investigation/CAPA inline in the table or via an expandable row/drawer mirroring the `v3.0.0` PDF snapshot?
3. **Submitted vs Open Deviations Badge:** Should `openDeviationsCount` in `RunSidebar` and `ExecutionView` continue counting `open + submitted` (`status !== "closed"`), or visually distinguish `open` (crimson) from `submitted` (sky info) to match `DeviationStatusBadge`?
4. **Bilingual Content Policy:** AI rationales, deterministic rule details, and vendor text are currently English inside an Indonesian UI (`docs/demo-runbook.md` §9). Do not auto-translate without practitioner/owner decision.
5. **Production Scale Expectations:** Confirm expected max Equipment count and URS row count per run before deciding whether `/` and `/runs` need server-side pagination/filtering vs lightweight client search.

### Verification Limitations Explicitly Documented
- **Pre-Execution / Pre-Approval Live States:** Live Chrome inspected `/protocol`, `/execution`, and `/report` in their initial empty/pre-start states (avoiding 38-row write mutations during a read-only audit). Populated states (`ProtocolRowsTable`, `ExecutionRowsTable`, `ExecutionRowDrawer`, `DeviationDetailDrawer`, `QualificationReportWorkbench`) were audited thoroughly via source code + Vitest tests, not live rendered pixels.
- **Live Keycloak 26 OIDC Re-Auth:** Verified via source code and Vitest mocks, not a live Keycloak container.
- **Automated `axe-core` Contrast Scan:** Not executed because neither `axe-core` nor Playwright is installed in `web/package.json`. Lowered-opacity disabled/zero-count states (`opacity-55` in `MatrixTable.tsx:259`, `opacity-65` in `LeftOutView.tsx:141`) warrant programmatic contrast verification once remediation begins.
