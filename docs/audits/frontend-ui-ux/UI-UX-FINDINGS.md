# Detailed UI/UX, Accessibility & Responsive Findings (`web/`)

**Audit Date:** 2026-12-01
**Evidence:** Live headless Chrome CDP renders (`16` screenshots across `1440×900`, `1366×768`, `1280×800`, `1024×768`, `768×1024`, `390×844` saved in `%TEMP%\traceq-audit-shots\`), DOM/computed-layout probes, ESLint (`jsx-a11y`), and full source inspection of `web/src/`.

> **Evidence Transparency:** Screens `/`, `/signin`, `/audit`, `/equipment/TP-201/documents`, `/runs/[runId]` (signed-out & signed-in Matrix + Drawer + PDF Modal + mobile drawer), `/findings`, `/draft`, `/rounds`, and `/protocol` (pre-start) were directly verified in live Chrome. Populated states of `/protocol`, `/execution`, and `/report` were audited via source code and Vitest tests (clearly tagged below).

---

## 1. Live Browser Verification Summary

| Viewport | Screens Inspected Live | Horizontal Overflow | Console / Network Diagnostics | Key Visual Observations |
|---|---|---|---|---|
| `1440×900` | Signed-out run, `/signin`, `/`, `/audit`, `/documents`, Matrix, Findings, Draft, Rounds, Protocol | `0px` | `404 /favicon.ico` (1 console error); zero React hydration errors | Crisp Slate-Teal palette, strong contrast, `y=232px` Matrix row 1. Defects visible: unframed signed-out run (`00-signedout-run-1440.png`), `SessionMenu` role pill clipped (`Dapat memutuskan · Dapat ...`), mixed sidebar casing, `Diff Lintas-Ronde (vs R0)`, `Draft` in protocol limits, raw JSON gap in `/audit`, 160-char pill inside `/draft` `<h1>`. |
| `1366×768` | Matrix + `MatrixDrawer`, `PdfCitationModal` | `0px` | Zero hydration errors | Drawer (`560–640px`) + auto-collapsed `56px` rail fit comfortably; `PdfCitationModal` (`85vw` iframe) renders cleanly (`04-pdf-modal-1366.png`). **Defect:** `asideWidth=56px`, `12` bare icons with `navLinksWithTooltipOrTitle: 0` (`03-matrix-drawer-1366.png`). |
| `1280×800` | Matrix | `0px` | Clean | Good density and legibility (`06-matrix-1280.png`). |
| `1024×768` & `768×1024` | Matrix / RunShell | `0px` | Clean | Sidebar transitions to slide-over drawer cleanly at `<1024px`. |
| `390×844` | `/`, Matrix, Mobile Drawer, `/audit` | `0px` page overflow | Clean | **Defects:** Zero link back to `/` or `/runs` in RunShell (`05-matrix-390.png`, `07-mobile-drawer-390.png`); `SessionMenu` button (`AK v`) has empty accessible name; `URS-TP201-001` wraps mid-ID; `CAKUPAN` column clips at right table edge without scroll affordance; `/audit` row 1 starts at `y=825px`. |

---

## 2. Finding Catalog (UI/UX, IA, Interaction, Accessibility, Responsiveness)

*(Data-correctness P0/P1 findings are detailed in [DATA-REPRESENTATION-AUDIT.md](DATA-REPRESENTATION-AUDIT.md) and cross-referenced here.)*

### P1 — High Severity

#### UX-01 — Mobile `<768px` Run Workspace Strands Users (No Exit to `/` or `/runs`) + Inverted `2xl:` Breadcrumb
- **Severity:** P1 · **Confidence:** High (live Chrome `390×844` verified: `05-matrix-390.png`, `07-mobile-drawer-390.png`)
- **Categories:** Information architecture, responsive behavior
- **Affected Pages:** All `/runs/[runId]/*` routes
- **Evidence:**
  - `web/src/components/RunContextBar.tsx:85-108`: `/runs` is `hidden 2xl:inline` and `/equipment` is `hidden md:inline`. At `390px`, `<header>` renders zero parent links (`headerVisibleHomeOrRunsLinks: []`).
  - `web/src/components/RunSidebar.tsx:444-447`: Mobile drawer renders `TraceQ` as a non-linked `<Dialog.Title>` and lists only run-internal stages + `/audit`.
  - At `2xl:`, `RunContextBar` displays `Semua run / Daftar Equipment / TP-201`, inverting the IA hierarchy (Equipment Registry is the root `/`, not a child of Runs History) and linking to duplicate `/equipment`.
- **Recommended Action:** Wrap mobile drawer `TraceQ` header in `<Link href="/">`, add explicit `Daftar Equipment` (`/`) and `Riwayat Analisis` (`/runs`) links to mobile drawer (or compact mobile back link in `RunContextBar`), and fix `2xl:` breadcrumb order to `Daftar Equipment / TP-201` (with optional `Riwayat Analisis` link separate from the hierarchy). **Effort:** S. **Risk:** Low.

#### UX-02 — `SessionMenu` Trigger Has Empty Accessible Name on `<640px` (WCAG 2.2 AA 4.1.2)
- **Severity:** P1 · **Confidence:** High (code + live `390×844` verified: `05-matrix-390.png`)
- **Categories:** Accessibility (WCAG 4.1.2 Name, Role, Value)
- **Affected Pages:** Every authenticated screen on `<640px`
- **Evidence:** `web/src/components/SessionMenu.tsx:62-85`: Initials avatar (`AK`) has `aria-hidden="true"`, `<ChevronDown>` has `aria-hidden="true"`, `{session.name}` has `hidden sm:inline-block`, `{roleLabel}` has `hidden xl:inline-block`, and `<button>` has no `aria-label`. On mobile, screen readers announce an unlabeled button.
- **Recommended Action:** Add `aria-label={t("menuAriaLabel", { name: session.name })}` on the `<button>` trigger. **Effort:** S. **Risk:** None.

#### UX-03 — Auto-Collapsed Icon-Rail Sidebar (`1024px`–`1535px`) Suppresses All Tooltips When Drawer Opens
- **Severity:** P1 · **Confidence:** High (live Chrome `1366×768` verified: `03-matrix-drawer-1366.png`; `asideWidth=56`, `navLinksWithTooltipOrTitle: 0`)
- **Categories:** Accessibility, interaction consistency, usability
- **Affected Pages:** All `/runs/[runId]/*` routes when a right drawer is open on `1366×768` or `1440×900`
- **Evidence:** `web/src/components/RunSidebar.tsx:216-258, 319-327`: When `autoCollapsedForDrawer` is `true` and manual `collapsed` is `false`, labels become `sr-only`, count pills hide, and 2px dots appear — **but `<Tooltip>` only wraps links when `if (collapsed)` (line 319)**.
- **Recommended Action:** Enable `<Tooltip>` whenever `collapsed || autoCollapsedForDrawer` (disabled via CSS/media or hidden above `2xl:` where the sidebar stays expanded). **Effort:** S. **Risk:** Low.

#### UX-04 — Unframed Full-Bleed Signed-Out `(run)` Prompt Lacks Landmarks (`<header>`, `<main>`, `<h1>`) & Drops Deep Sub-Routes
- **Severity:** P1 · **Confidence:** High (live Chrome verified: `00-signedout-run-1440.png`; `hasHeader: false, hasMain: false, h1Count: 0`)
- **Categories:** Accessibility (WCAG 1.3.1), visual consistency, workflow recovery
- **Affected Pages:** All `/runs/[runId]/*` when unauthenticated
- **Evidence:** `web/src/app/(run)/runs/[runId]/layout.tsx:21-24` returns bare `signedOutPrompt(\`/runs/\${encodeURIComponent(runId)}\`)` directly inside `<body>`, glued to `y=0` with no padding, shell, `<header>`, `<main>`, or `<h1>`, and drops sub-paths (`/protocol`, `/execution`, `/report`, `?selected=...`). Also creates two conflicting signed-out patterns (`SignedOutAlert` on `/` & `/audit` vs `EmptyState` on `/runs` & `(run)`).
- **Recommended Action:** Render a minimal header + `<main className="mx-auto max-w-[1280px] px-4 py-6">` + `<h1>` + `SignedOutAlert`, and forward the full requested path into `?next=`. **Effort:** S. **Risk:** Low.

#### UX-05 — Dirty-Form Guard Bypasses on Filter Change, Broken `"0 / N"` Drawer Nav, Wiped Return/Withdraw Reasons & Stacked Drawers
- **Severity:** P1 · **Confidence:** High (code-verified)
- **Categories:** Interaction design, data-loss prevention, workflow reliability
- **Affected Pages:** `/runs/[runId]`, `/draft`, `/protocol`, `/execution`
- **Evidence:**
  1. `ProtocolDraftView.tsx:268` passes `setActiveFilter` directly to `<FilterBar>`, bypassing `isFormDirty` — filtering out `selectedStepId` silently closes `DraftStepDrawer` and discards unsaved `Reason for Change`.
  2. `MatrixTable.tsx:169-176` and `AssembledProtocolView.tsx:372` bypass `isFormDirty` on filter change; when the new filter hides `selectedId`/`selectedReq`, `selectedIndex` becomes `-1`, causing `DrawerNavHeader` (`MatrixDrawer.tsx:367`) to render **`"0 / N"`** and break Prev/Next navigation.
  3. `ProtocolStatusPanel.tsx:216, 418` (`approval.return`, `controls.withdraw`) use plain `<form action={...}>` instead of `useActionState`, wiping typed `Reason for Change` on `409`/`422` errors (contradicting `docs/DESIGN.md` §5).
  4. `ExecutionView.tsx:425-475` opens `ExecutionResultDrawer` without closing `ExecutionRowDrawer`, stacking two Radix `Dialog` overlays at identical `z-50`.
- **Recommended Action:** Route filter changes through dirty-form confirmation (or keep the open drawer bound to the full unfiltered list when its row is filtered out so index never becomes `-1`); migrate Return/Withdraw forms to `useActionState` echoing submitted reason; close `ExecutionRowDrawer` (or replace content cleanly) before opening `ExecutionResultDrawer`. **Effort:** M. **Risk:** Low–Medium.

#### UX-06 — Skipped Heading Hierarchy (`H1 → H3 → H2`) on `/protocol` & 160-Char Disclaimer Inside `<h1>` on `/draft`
- **Severity:** P1 · **Confidence:** High (live Chrome verified: `02-protocol-1440.png`, `02-draft-1440.png`; `/protocol` `headings: "H1>H3>H3>H2"`)
- **Categories:** Accessibility (WCAG 1.3.1 / `docs/DESIGN.md` §2.3 violation)
- **Affected Pages:** `/runs/[runId]/protocol`, `/runs/[runId]/draft`
- **Evidence:**
  - `ProtocolStatusPanel.tsx:56, 68, 89`: `StartForm` renders `<h3>` inside `EmptyState` (`<p>`), skipping `<h2>` before the `Limits` section's `<h2>`.
  - `web/src/app/(run)/runs/[runId]/draft/page.tsx:61-65`: embeds full 2-sentence `<EvidenceLabelPill kind="devOnly">` inside `PageHeader` `title` (`<h1>`).
- **Recommended Action:** Render `<h2>` for `StartForm` option titles when inside `EmptyState`; move `EvidenceLabelPill` out of `<h1>` into a sibling badge row or `PageHeader` `trailing` slot. **Effort:** S. **Risk:** Low.

#### UX-07 — `AuditView` Exposes Raw DB Internals, Unguided Free-Text Filters, Empty Header Cell & `y=825px` Mobile Pushdown
- **Severity:** P1 · **Confidence:** High (live Chrome verified: `02-audit-1440.png`, `AuditView.tsx:103-248`)
- **Categories:** Domain-to-UI translation, information design, responsive behavior
- **Affected Pages:** `/audit`
- **Evidence:** Free-text `Aksi` and `Jenis rekaman` inputs require internal enum memorization (`review round opened`, `review_round`); table prints raw `demo-0001` and truncated 40-char JSON with a blank `<th>` above `Detail JSON`; on `390×844`, 6 stacked filter fields push row 1 to `y=825px` (below the fold).
- **Recommended Action:** Replace `action`/`record_type` inputs with curated `<FieldSelect>` dropdowns mapped to localized Indonesian GMP labels; summarize change fields human-readably while retaining `Detail JSON` drawer; make filter bar collapsible on `<640px`; migrate table/links to `<DataTable>` and `buttonClasses`. **Effort:** M. **Risk:** Low.

---

### P2 — Medium Severity

#### UX-08 — Matrix Scanning Friction: Two Adjacent `"Semua"` Controls, No Search/Sort, `replaceState` Back-Button Trap
- **Severity:** P2 · **Confidence:** High (live Chrome verified: `02-matrix-1440.png`, `MatrixTable.tsx:128, 229-286`)
- **Categories:** Information design, interaction consistency
- **Evidence:**
  - Matrix toolbar places pill `Semua 38` directly above an unlabelled `<select>` reading `Semua` (`aria-label` only, zero visible label).
  - Zero tables across the entire application offer text search, column sorting, or sticky headers.
  - `MatrixTable`, `ProtocolDraftView`, and `AssembledProtocolView` sync `?selected=` with `history.replaceState` (so pressing browser Back exits the entire page instead of closing the drawer), while `ExecutionView` lacks both `?selected=` and `J`/`K` keyboard shortcuts.
- **Recommended Action:** Add visible label `"Status keputusan:"` before the `<select>`, add lightweight client search on Matrix/Execution tables, switch drawer URL sync to `pushState` (or document intentional `replaceState` consistently), and bring `J`/`K` + `?selected=` parity to `ExecutionView`. **Effort:** M.

#### UX-09 — 17 Hand-Rolled Tables & Drifted Action Buttons Bypass Shared Design System Primitives
- **Severity:** P2 · **Confidence:** High (static scan verified: `17` raw `<table>` across `14` files vs `4` `<DataTable>` across `3` files)
- **Categories:** Visual consistency, design system governance
- **Evidence:** Cell padding varies (`px-3 py-2`, `px-3 py-2.5`, `px-3.5 py-2.5`, `px-4 py-3`), `thead` tint varies (`bg-sunken/70` vs `bg-sunken`), row borders vary (`divide-y` vs `border-b`), and `<DataTable>` itself (`ui.tsx:147`) uses `[&_tbody_tr:hover_td]:bg-sunken/40` which omits `<th scope="row">`. Primary/secondary/cancel action buttons bypass `<Button>` in `MatrixDrawer.tsx`, `ElectronicSignatureDialog.tsx`, `ProtocolStatusPanel.tsx`, `ProtocolChecklistPanel.tsx`, `ExecutionSummaryPanels.tsx`, and `AuditView.tsx`. *(Note: Raw `<button>` total is `110` vs `110` `<Button>`, but many raw buttons are legitimately semantic row triggers, filter pills, or close icons — do not blindly wrap those.)*
- **Recommended Action:** Fix `<DataTable>` row-hover selector to include `th`, add a `compact` density tier if needed, and migrate raw tables + action buttons opportunistically per touched feature. **Effort:** L (incremental).

#### UX-10 — 13 Raw `"Draft"` Terminology Violations, `71`-Word Conflict Catch-All & Duplicated `StartForm` Copy
- **Severity:** P2 · **Confidence:** High (verified via `web/messages/id.json` & `02-protocol-1440.png`)
- **Categories:** Domain terminology consistency, error clarity
- **Evidence:**
  - `13` occurrences of `\bDraft\b` in `web/messages/id.json` (L652, 654, 655, 681, 725, 733, 734, 794, 815, 819, 893, 899, 1626) violate `docs/DESIGN.md` §4 (*"status `Sedang Disusun` (never raw 'Draft')"*).
  - `protocol.errors.conflict` (L893) packs 7–8 different failure reasons into a single `71`-word sentence.
  - `StartForm` hybrid card (`02-protocol-1440.png`) repeats the exact same explanation above and below its two evidence pills.
- **Recommended Action:** Replace all `13` occurrences with `Sedang Disusun`, map structured backend `409` codes to targeted messages, and remove the duplicate paragraph in `StartForm`. **Effort:** S–M.

#### UX-11 — Workflow Routing Anomalies (`nextAction` False-Ready & Non-Draft Route, Dead `Unggah draf` Link, Duplicate `/equipment`)
- **Severity:** P2 · **Confidence:** High (code-verified)
- **Categories:** Workflow clarity, information architecture
- **Evidence:**
  - `RunContextBar.tsx:41-68`: `(badges?.matrix ?? 0) === 0` sets `ready: true` (primary teal CTA) even when `badges` failed to load (`undefined`).
  - `RunContextBar.tsx:48-51`: On `/findings` without a review package (`!pkg`), `nextAction` routes to `/rounds` instead of `/protocol`.
  - `EquipmentRegistryView.tsx:322-329`: Links `Unggah draf` unconditionally even when server draft uploads are disabled (`404` dead-end).
  - `EquipmentRegistryView.tsx:439` vs `web/src/lib/apiProxy.ts:7`: Tag regex requires 2–32 chars (`{1,31}`) on client vs 1–64 chars (`{0,63}`) on proxy.
- **Recommended Action:** Guard `nextAction.ready` on `badges !== undefined`, route `!pkg && !roundBadge` to `/protocol`, gate `Unggah draf` on capability, redirect `/equipment` → `/`, and align tag regex. **Effort:** S–M.

#### UX-12 — Potential Contrast Risk on Lowered-Opacity `0`-Count Chips (Needs Programmatic Check)
- **Severity:** P2 (Pending verification) · **Confidence:** Medium (code-verified; `axe-core` not installed)
- **Categories:** Accessibility (WCAG 1.4.3 Contrast)
- **Evidence:** `MatrixTable.tsx:259` applies `opacity-55` to `0`-count coverage toggles (visible on `Belum dinilai` in `02-matrix-1440.png` and `05-matrix-390.png`); `LeftOutView.tsx:141` applies `opacity-65` to `0`-count cards. Reducing `#47515e` (`--color-cov-none-fg`) to `55%` opacity over `#eceff3` lowers effective contrast below WCAG AA `4.5:1`.
- **Recommended Action:** Replace `opacity-55`/`opacity-65` with explicit muted surface/border tokens keeping text at `--color-ink-muted` (`#475569`, >6:1 on white/canvas). **Effort:** S.

---

### P3 — Low Severity (Polish)

#### UX-13 — Sidebar Mixed Capitalization, Clipped `SessionMenu` Role Pill, Missing `favicon.ico`, Mobile Matrix ID Wrap & Stale Loading Copy
- **Severity:** P3 · **Confidence:** High (live Chrome verified: `02-matrix-1440.png`, `05-matrix-390.png`)
- **Evidence:**
  1. `RunSidebar` (`web/messages/id.json` `runHeader`) mixes 6 Title Case items (`Dokumen Acuan`, `Pra-Tinjauan Draf`, `Dokumen & Ronde`, `Protokol Kualifikasi`, `Laporan Kualifikasi`, `Audit Trail`) with 5 sentence case items (`Matriks & triase`, `Temuan pra-tinjauan`, `Eksekusi & deviasi`, `Yang tidak dimasukkan`, `Hasil evaluasi`).
  2. `SessionMenu.tsx:80` (`max-w-[180px] truncate`) clips `"Dapat memutuskan · Dapat mengeksekusi"` to `"Dapat memutuskan · Dapat ..."` even at `1440px`.
  3. Live Chrome console logs `404 http://127.0.0.1:3000/favicon.ico`.
  4. `MatrixTable.tsx:404` lacks `whitespace-nowrap`, wrapping `URS-TP201-001` mid-ID on `390px` (`05-matrix-390.png`), and horizontal table overflow has no subtle scroll cue.
  5. `web/src/app/(home)/loading.tsx` still displays stale `"Memuat daftar run..."` even though `/` is now `Daftar Equipment`.
  6. `RoundsWorkbench.tsx:330` uses `doc_type === "risk_assessment"` to switch non-PDF preview label instead of checking MIME/extension.
- **Recommended Action:** Standardize sidebar to Title Case (matching `docs/DESIGN.md` §3), add `web/src/app/icon.svg`, widen/compact `SessionMenu` role badge, add `whitespace-nowrap` on Matrix ID button, update `(home)/loading.tsx` copy, and check file format/MIME in `RoundsWorkbench`. **Effort:** S.
