# Design System & Governance Recommendations (`web/`)

**Audit Date:** 2026-12-01
**Baseline:** [ADR 0014](../../adr/0014-web-ui-architecture-tailwind-v4-radix-and-design-system.md), [docs/DESIGN.md](../../DESIGN.md), `web/src/app/globals.css`, `web/src/components/ui/`, `web/src/colour-literals.test.ts`.

---

## 1. Strategic Verdict: Govern & Consolidate — Do NOT Replace

TraceQ already has a **well-architected, enforceable design system** built on Tailwind CSS v4 (`@theme` with `--color-*: initial`), owned `radix-ui` primitives, `lucide-react`, bundled `@fontsource-variable/inter`, and `169` automated colour-literal guard tests (`web/src/colour-literals.test.ts`).

**Do NOT introduce shadcn CLI bloat, MUI/Chakra/Mantine, Base UI migration, Storybook, or a new theme.** Every design-system issue uncovered by this audit can be solved by extending the existing primitives in `web/src/components/ui/` and closing three concrete governance gaps: **tables, action buttons, and terminology/copy**.

---

## 2. Visual Direction, Tokens & Colour System

### 2.1 Keep Intact
- **Precision Clinical Slate-Teal** three-tier surface hierarchy (`--color-canvas` `#f4f6f8`, `--color-surface` `#ffffff`, `--color-sunken` `#edf1f5`), `--color-accent` `#0f766e`, `--color-input-border` `#7a899c` (WCAG 1.4.11 ≥ 3:1), and light-only posture.
- **Six semantic Coverage token triples** (`covered`, `partial`, `site`, `gap`, `conflict`, `none`), each paired with a leading icon/shape and explicit Indonesian text label.
- **Neutral `SignatureBadge` (`Hash cocok`)** — never green, preserving the GMP distinction between hash integrity and regulatory approval.
- **Minimum typography floor:** `11px`–`12px` (`text-[11px]`/`text-xs`) with `text-[10px]` forbidden, and mandatory `tabular-nums` on IDs, measurements, counts, and timestamps.

### 2.2 Targeted Token & Contrast Refinements
1. **Eliminate opacity-based muting on readable text (`UX-12`):** Replace `opacity-55` (`MatrixTable.tsx:259`) and `opacity-65` (`LeftOutView.tsx:141`) on `0`-count pills/cards with explicit surface/border tokens keeping foreground at `--color-ink-muted` (`#475569`) so text remains ≥ 4.5:1 WCAG AA even at `0` count.
2. **Add `web/src/app/icon.svg`:** Reuse the `BrandMark` vector as the site icon to eliminate the `404 /favicon.ico` console error while staying 100% self-hosted/offline.
3. **Standardize sidebar & navigation casing (`UX-13`):** Align all `11` `RunSidebar` labels in `web/messages/id.json` (`runHeader`) to Title Case matching `docs/DESIGN.md` §3 (`Matriks & Triage`, `Temuan Pra-Tinjauan`, `Eksekusi & Deviasi`, `Yang Tidak Dimasukkan`, `Hasil Evaluasi`).

---

## 3. Spacing, Layout & Density Rules

TraceQ's clinical density (`3.5 / 4`) is a strength. Preserve purposeful density differences rather than forcing identical spacing everywhere:

| Context | Density Tier | Target Cell / Form Padding | Rationale |
|---|---|---|---|
| **Triage & Execution Tables** (`MatrixTable`, `ProtocolRowsTable`, `ExecutionRowsTable`, `ProtocolDraftView`, `AuditView`) | `dense` / `compact` | `px-3 py-2` (`text-xs` / `13px`) | Maximizes above-the-fold scannability at `1366×768` (`y ≈ 232px`) without sacrificing click targets. |
| **Registry & History Tables** (`EquipmentRegistryView`, `RunsPage`, `RoundsWorkbench`, `EvalView`) | `comfortable` | `px-3.5 py-2.5` (`text-sm`) | Gives room for multi-line badges, lifecycle metadata, and primary links. |
| **Approval / Signature / Upload Forms** (`ElectronicSignatureDialog`, `EquipmentVaultView`, `ExecutionResultDrawer`) | `spacious` | `space-y-4` with explicit labels & `FormControls` | Reduces input errors on high-stakes GMP mutations and Reason for Change fields. |

**Layout Shell Rules to Enforce:**
- **Authenticated & Signed-Out Parity:** Every route — including signed-out `(run)` — must render inside a landmarked shell (`<header>` + `<main>` + `<h1>`) using the single `SignedOutAlert` pattern (retiring the divergent `EmptyState` `signedOutPrompt` variant).
- **Responsive RunShell Escape Hatch:** Mobile `<768px` must always provide an explicit path back to `/` (`Daftar Equipment`) and `/runs` (`Riwayat Analisis`), and `1024px`–`1535px` auto-collapsed icon rails must always expose `<Tooltip>` labels.

---

## 4. Component Primitive Rules & Allowed Exceptions

### 4.1 `<DataTable>` (`web/src/components/ui/ui.tsx`)
- **Immediate bug fix:** Change `[&_tbody_tr:hover_td]:bg-sunken/40` (`ui.tsx:147`) to highlight both `td` and `th` (`[&_tbody_tr:hover_td]:bg-sunken/40 [&_tbody_tr:hover_th]:bg-sunken/40`) so `<th scope="row">` cells never stay unhighlighted on hover.
- **Density prop:** Support `density="compact" | "dense" | "comfortable"` with consistent `thead` background (`bg-sunken/70`), hairline borders (`border-border`), and optional sticky header class (`sticky top-0 z-10 bg-sunken`) for long tables.
- **Table anatomy rules:**
  - Always use semantic HTML `<table>`, `<thead>`, `<th scope="col|row">` (never `role="grid"` for read-only/triage tables).
  - Never leave an empty `<th>` header cell above action columns (use `sr-only` label such as `"Detail"` in `AuditView`).
  - Apply `whitespace-nowrap tabular-nums` to all requirement/step ID trigger buttons (`URS-TP201-001`, `OQ-01`).
  - Provide a subtle horizontal scroll fade/hint on `<640px` when wide tables overflow horizontally (`05-matrix-390.png`).

### 4.2 `<Button>` vs Semantic Raw `<button>`
- **Use `<Button>` / `buttonClasses` (`primary`, `secondary`, `soft`, `quiet`, `danger`):** Mandatory for all primary/secondary/cancel/destructive action buttons, modal triggers, form submit/reset buttons, and link-styled action buttons (remediating drift in `MatrixDrawer`, `ElectronicSignatureDialog`, `ProtocolStatusPanel`, `ProtocolChecklistPanel`, `ExecutionSummaryPanels`, `AuditView`).
- **Keep raw semantic `<button>` (Justified Exceptions — Do NOT wrap in `<Button>`):**
  - Primary ID row triggers inside `<table>` cells (`URS-TP201-001`), per `docs/DESIGN.md` §6.
  - Compact coverage/status toggle filter pills with custom semantic token triples.
  - Master-detail split-pane row items (`FindingsView`).
  - Radix icon-only close buttons (`X`) with `aria-label`.

### 4.3 Drawers, Modals & Forms
- **Single Active Drawer Rule:** Never stack two right slide-over drawers at identical `z-50` (`ExecutionView.tsx:425-475`). Opening a secondary action drawer (`ExecutionResultDrawer`) must either close `ExecutionRowDrawer` first or transition cleanly inside the single drawer frame.
- **Mandatory `useActionState` + Dirty-Form Guard:** Every form collecting `Reason for Change` — including `ProtocolStatusPanel` Return/Withdraw (`lines 216, 418`) — must preserve user input on `409`/`422` errors, and filter/tab changes must never silently discard dirty drawer state or yield a `"0 / N"` `DrawerNavHeader`.
- **No Unlabelled `<select>` Filters:** Every `<select>` in toolbars (`MatrixTable` decision-status filter) must pair with a visible label or inline prefix (`Status: Semua`), not rely solely on `aria-label`.

---

## 5. Chart & Data-Formatting Guidelines

1. **No Charts by Default:** Do not introduce charting libraries. Only add visual bars where comparing bounded ratios (`EvalView` `k/n` bars).
2. **Exact Numeric Precision (`formatExactNumber`):** Never truncate GMP limits or measurements with `maximumFractionDigits: 3`. Preserve full `Decimal` precision formatted for `id-ID` (`1,0004`, `0,0004`).
3. **Consistent Locale Formatting:** All currency estimates (Vault USD, Eval USD) and file sizes (MB) must use `Intl.NumberFormat("id-ID")` rather than mixing US `$0.00` / `.toFixed(1)` with `0,039 USD`.
4. **Severity-First Evidence Summary:** Whenever a compact summary condenses multiple evidence items (`RequiredObservedUnit`), always select by worst-case GMP precedence: `fail` > `ambiguous` > `pass` (never blind `evidence[0]`).

---

## 6. Accessibility & Governance Guardrails (Lightweight, High Leverage)

Keep governance enforceable with the same low-friction test philosophy that made `colour-literals.test.ts` succeed:

1. **Keep Existing Automated Guards:** `web/src/colour-literals.test.ts`, `eslint-plugin-jsx-a11y` (`--max-warnings=0`), and `tsc --noEmit` (`strict` + `noUncheckedIndexedAccess`).
2. **Add 3 Lightweight Vitest Governance Tests (Zero New Dependencies):**
   - **Terminology guard:** Assert that protocol-status keys in `web/messages/id.json` never contain raw `\bDraft\b` (preventing regression of `UX-10` / `docs/DESIGN.md` §4).
   - **Precision formatter guard:** Assert `RequiredObservedUnit` and `ExecutionRowDrawer` render `1.0004` and `0.0004` without 3-decimal rounding (`DATA-01`).
   - **Heading & landmark smoke assertions:** Assert `<h1>` presence, zero skipped heading levels (`H1→H2→H3`), and non-empty `SessionMenu` accessible name on rendered page tests (`UX-02`, `UX-04`, `UX-06`).
3. **Keep `docs/DESIGN.md` Synchronized on Every UI Epic:** Specifically correct `docs/DESIGN.md:78` on `/runs` auth behavior and enforce the existing `390px` / `1366px` / `1440px` visual checkpoint rule from `AGENTS.md` §4 before merging UI epics.

---

## 7. Final Adversarial Self-Review of Audit Conclusions

Before finalizing all 8 audit reports, every conclusion was challenged against Section 16 criteria:
- **Did we accept the user's hypotheses blindly?** No — we explicitly refuted hypothesis #1 (visual attractiveness / re-theming) with live screenshot evidence, refuted L0's inflated raw-button metric (`70 vs 38` → corrected to `110 vs 110` and scoped strictly to action buttons), and corrected L0's word count on `protocol.errors.conflict` (`88` → `71`).
- **Did we separate domain/data defects from styling?** Yes — the 4 P0 defects are strictly data-precision, witness-count, report-ID, and `401→404` reliability bugs, prioritized well ahead of P3 polish.
- **Did we verify live browser behavior vs code-only inspection?** Yes — 16 live headless Chrome screenshots across `1440×900`, `1366×768`, `1280×800`, `1024×768`, `768×1024`, and `390×844` were captured and visually inspected, and uninspected populated states (`/protocol`, `/execution`, `/report`) plus live Keycloak OIDC and `axe-core` contrast checks are explicitly flagged as limitations rather than claimed as visually verified.
- **Did we avoid unnecessary abstractions or library churn?** Yes — zero new packages recommended; TanStack Table, TanStack Query, AG Grid, Recharts, `nuqs`, `pdfjs-dist`, and Storybook are explicitly rejected with cost-benefit rationale.
