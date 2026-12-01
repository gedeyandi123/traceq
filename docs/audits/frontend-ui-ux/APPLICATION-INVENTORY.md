# Application & Technical Inventory (`web/`)

**Audit Date:** 2026-12-01
**Source of Truth:** `web/package-lock.json`, `web/package.json`, `web/tsconfig.json`, `web/next.config.ts`, `web/src/app/`, `web/src/components/`, `web/src/runs/fetchers.ts`.

---

## 1. Exact Installed Technology Stack

Verified directly against `web/package-lock.json` (not only semver ranges in `package.json`):

| Layer | Package / Tool | Exact Installed Version | Configuration & Notes |
|---|---|---|---|
| **Framework** | `next` | `16.4.6` | App Router, `force-dynamic`, `optimizePackageImports: ["radix-ui"]`, strict CSP & security headers in `web/next.config.ts` |
| **UI Runtime** | `react` / `react-dom` | `19.3.1` | React 19 `useActionState`, Server Components + Server Actions |
| **Language** | `typescript` | `5.9.3` | `strict: true`, `noUncheckedIndexedAccess: true`, `tsc --noEmit` exit `0` |
| **Styling** | `tailwindcss` / `@tailwindcss/postcss` | `4.3.5` | CSS-first `@theme` with `--color-*: initial` in `web/src/app/globals.css`; light-only (ADR 0014) |
| **Primitives** | `radix-ui` | `1.8.1` | Owned wrappers in `web/src/components/ui/` (Dialog, Tabs, Tooltip, Popover/Dropdown) |
| **Icons** | `lucide-react` | `1.79.0` | Consistent stroke icon set across shell, badges, and tables |
| **Typography** | `@fontsource-variable/inter` | `5.3.0` | Bundled offline via `next/font/local` (zero external font CDN) |
| **Internationalization** | `next-intl` | `4.15.1` | Single locale `id-ID` (`web/messages/id.json`), namespace-scoped client providers |
| **API Client & Types** | `openapi-fetch` / `openapi-typescript` | `0.17.0` / `7.13.0` | Generated OpenAPI contract at `web/src/api/schema.ts` |
| **Charts / Data Grid / Forms / State** | *(None installed)* | N/A | Semantic HTML tables, custom `<DataTable>`, native HTML forms + React 19 `useActionState`, `React.cache` on server |
| **Unit Testing** | `vitest` / `@testing-library/react` / `jsdom` | `5.1.0` / `16.3.3` / `31.0.1` | `55` test files / `548` passing tests (incl. `169` colour-literal guard tests); `@testing-library/user-event` `14.6.13` |
| **Linting & A11y** | `eslint` / `eslint-plugin-jsx-a11y` / `eslint-plugin-react-hooks` | `9.39.5` / `6.10.2` / `7.1.1` | `eslint src --max-warnings=0` exit `0` |
| **E2E / A11y Runtime** | *(None installed)* | N/A | No Playwright or `axe-core` in `web/package.json` |

**Codebase Composition (`web/src/`):**
- `94` non-test `.tsx` files (`56` marked `"use client"`, `38` Server Components / server modules).
- `67` flat non-test files inside `web/src/components/` (`26` files exceed `350` LOC; largest: `EquipmentVaultView.tsx` at `1,138` LOC).
- `16` Next.js App Router pages across `2` route groups (`(home)` and `(run)`) + `15` BFF/Auth Route Handlers under `web/src/app/api/`.

---

## 2. User Roles & Permission Model

Derived from `web/src/lib/persona.ts`, `GLOSSARY.md`, ADR 0012, and ADR 0013:

| Role / Capability | Demo Persona(s) | Permitted Actions | Separation of Duties Constraints |
|---|---|---|---|
| **Deciding (`mayDecide`)** | Ayu Kartika Sari (`demo-0001`), Budi | Register/edit Equipment, upload Vault docs & Protocol Drafts, trigger analysis, decide Coverage/Findings/Draft proposals, close Review Rounds, start/edit/submit/withdraw Protocol, write Deviation Investigation/CAPA | Cannot approve a Protocol they prepared, decided on, or whose Pinned Revision / Equipment reference docs they uploaded/imported |
| **Approving (`mayApprove`)** | Dewi (`approving`) | Approve or Return submitted Protocol, close Deviations (`Deviation Closure`), issue Qualification Report, export Round reports | Must be independent of Preparer, decision author, uploader/importer, and Investigation author |
| **Executing (`mayExecute`)** | Citra (`executing`) | Record Execution Results & Retests, attach instrument/calibration metadata, open manual Deviations | Cannot act as Witness for a Test Step they performed |
| **Witnessing (`mayWitness`)** | Eko (`witnessing`) | Confirm or void Witness confirmation on `witness_required` Test Steps | Never the Performer of the same attempt |
| **Read-Only (`read-only`)** | Viewer persona | Inspect Equipment, Matrix, Findings, Draft, Rounds, Protocol, Execution, Report, Diagnostics, Audit Trail | Zero mutating controls enabled |

---

## 3. Complete Route & Screen Inventory

### 3.1 `(home)` Shell (`1280px` max-width, top header with `HomeNavLinks`: `Daftar Equipment` / `Riwayat Analisis` / `Audit Trail`)

| Route | Page Name | Business Purpose | Main Entities | Primary Tasks & Interactions | Data Dependencies | Auth / Permissions | Key Observed Issues |
|---|---|---|---|---|---|---|---|
| `/` | Daftar Equipment | Primary landing Equipment Registry with qualification lifecycle summary | `Equipment`, latest `ReviewRound`, `Protocol`, `Execution`, `QualificationReport` | Inspect fleet status; `+ Daftarkan Equipment`; `Ubah Info`; jump to Vault, Draft Upload, or latest Run | `fetchEquipmentList`, `fetchDemoPresets` | Signed-in (`401` → `SignedOutAlert`); `mayDecide` for mutations | Verbatim 78-line duplicate of `/equipment`; `0 dok. acuan` for corpus-imported TP-201; unconditional `Unggah draf` link; no search/filter/sort |
| `/equipment` | Daftar Equipment (Duplicate) | Identical copy of `/` | Same as `/` | Same as `/` | Same as `/` | Same as `/` | **Duplicate route** (`web/src/app/(home)/equipment/page.tsx`); `RunContextBar` links here instead of `/` |
| `/equipment/[equipment]/documents` | Dokumen Acuan (Vault) | Manage browser-uploaded reference documents (PDF/XLSX) and trigger Matrix/Findings analysis | `vault_documents`, `AnalysisJob`, `DemoPreset` | Upload URS/vendor files (`doc_id`, `rev`), inspect revisions, `Jalankan Analisis`, poll/cancel job, open resulting Run | `fetchEquipmentVault`, `fetchDemoPresets`, BFF job polling | Signed-in; `mayDecide` to upload/analyze | Shows `0 dokumen` for corpus-imported TP-201; `$0.00` US format; exits `(run)` context with no link back to active run; `1,138`-LOC monolith |
| `/equipment/[equipment]/upload` | Unggah Draf Protokol | Standalone upload page for external Protocol Draft PDFs | `DraftUploadJob`, `document_versions` | Upload synthetic PDF draft, monitor job polling, open Draft Pre-review or Rounds | `fetchDraftUploads`, BFF polling | Signed-in + `mayDecide` (`403` → `EmptyState`) | `signedOut` copy ignores `oidcMode`; omits `demoPresets` unlike inline upload; duplicates `/draft` & `/rounds` upload |
| `/runs` | Riwayat Analisis | Chronological table of all imported/executed analysis runs | `RunSummary` | Locate and open a specific Run workspace | `GET /runs` | Signed-in (`session === null` → `signedOutPrompt`) | Contradicts `docs/DESIGN.md:78` ("Unauthenticated-safe"); masks `401` as *"API unavailable"*; uses `EmptyState` instead of `SignedOutAlert`; no search/sort |
| `/audit` | Audit Trail | Immutable read-only GMP change log with keyset pagination | `AuditEntry` (`old_value`, `new_value`, `reason`, `actor`) | Filter audit records, inspect raw JSON changes in `AuditDetailDrawer`, paginate (`before_id`) | `fetchAuditTrailServer` (`GET /audit`) | Signed-in (`401` → `SignedOutAlert`) | Raw snake_case DB `action`/`record_type` & UUIDs; unguided free-text filters; `390px` pushes row 1 to `y=825px`; raw `<Link>` buttons |
| `/signin` | Masuk | Demo persona selector or Keycloak OIDC Authorization Code + PKCE sign-in | `Persona` / OIDC session | Sign in, switch persona, return to `?next=` URL | `listPersonas` or `/api/auth/login` | Public | Clean & clear; unused `signin.signedInAs` i18n key |

### 3.2 `(run)` Shell (Persistent collapsible left `RunSidebar` `256px` / `56px` rail + sticky `48px` `RunContextBar`)

Shared layout `web/src/app/(run)/runs/[runId]/layout.tsx` runs `5` parallel `React.cache` calls on every child navigation: `fetchRun`, `fetchDecisionCounts`, `fetchRounds`, `fetchProtocol`, `fetchExecution`.

| Route | Page Name | Business Purpose | Main Entities | Primary Tasks & Interactions | Data Dependencies | Auth / Permissions | Key Observed Issues |
|---|---|---|---|---|---|---|---|
| `/runs/[runId]` | Matriks ketertelusuran | Triage URS coverage proposals (`6` classes) against vendor evidence | `MatrixRow`, `Evidence`, `ProposalDecision` | Filter by coverage/status, open `MatrixDrawer`, accept/override class + Reason for Change, inspect PDF citation (`PdfCitationModal`), `J`/`K` nav | Layout + `GET /matrix` + `loadDecisions` | Signed-in; `mayDecide` to decide | `fetchRun` masks `401`/5xx as 404; drops `site_only`/`transport_sensitive`; 3-decimal rounding; 2 adjacent `"Semua"` controls; `evidence[0]` bias; dirty-guard filter bypass → `"0 / N"`; `replaceState` breaks Back; `390px` mid-ID wrap |
| `/runs/[runId]/findings` | Temuan pra-tinjauan | Triage deterministic Check Findings, AI Findings, and Missing Documents | `CheckFinding`, `AiFinding`, `MissingDocument`, `ProposalDecision` | Switch tabs (`Temuan pemeriksaan & AI` / `Dokumen yang tidak ada`), filter, inspect split-pane detail, accept/reject + reason | Layout + `GET /findings` + `loadDecisions` | Signed-in; `mayDecide` | API errors → `notFound()`; English prose in Indonesian UI; clean 1440px split-pane |
| `/runs/[runId]/draft` | Pra-Tinjauan Draf | Inspect external Protocol Draft steps & findings, or upload draft PDF when none attached | `DraftStep`, `DraftFinding`, `DocumentFinding`, `DraftUploadJob` | Filter steps (`Semua`, `Ada temuan`, `Tidak dibandingkan`), inspect `DraftStepDrawer`, decide findings, upload next PDF rev | Layout + `GET /protocol-draft` + `loadDecisions` + `fetchDraftUploads` + `fetchDemoPresets` | Signed-in; `mayDecide` | Fires `404` `GET /protocol-draft` even when `review_package == null`; 160-char disclaimer inside `<h1>`; dirty-guard bypassed on filter change; dead `signedOut` branch |
| `/runs/[runId]/rounds` | Dokumen & Ronde | Review Round history, cross-round finding diff, `document_versions` table, PDF report exports | `ReviewRound`, `RoundDiff`, `DocumentVersion`, `RoundExport` | Inspect `R1`/`R2` history, close Round (Radix modal), view `16` corpus docs, export/download Round PDF, upload next draft rev | Layout + `fetchRounds` + `fetchDraftUploads` + `fetchDemoPresets` | Signed-in; `mayDecide` close; `mayDecide\|mayApprove` export | Phantom `"Diff Lintas-Ronde (vs R0)"` on R1; `16` docs vs Vault `0`; fragile `doc_type === "risk_assessment"` non-PDF heuristic; dead `signedOut` branch |
| `/runs/[runId]/protocol` | Protokol Kualifikasi (IQ/OQ) | Assemble, edit, submit, approve, return, or withdraw controlled IQ/OQ Protocol | `Protocol`, `ProtocolRow`, `FrozenCopy`, `ElectronicSignature` | Start hybrid or matrix-only protocol, edit/add/map rows in `ProtocolRowDrawer`, review checklist, submit/approve/return/withdraw with `ElectronicSignatureDialog`, download approved PDF | Layout + `loadDecisionSummary` + `signingAuthState` + `fetchProtocol` | `mayDecide` prepare; `mayApprove` approve/return | Skipped heading `H1→H3→H2`; duplicated hybrid start text; `13` raw `"Draft"` strings; `71`-word catch-all `conflict` error; Return/Withdraw forms wipe reason on error; dirty-guard filter bypass |
| `/runs/[runId]/execution` | Eksekusi & Deviasi | Execute approved Protocol steps, record Results/Retests, witness confirmations, open/close Deviations, complete Execution | `Execution`, `ExecutionRow`, `Attempt`, `WitnessConfirmation`, `Deviation`, `Investigation`, `CAPA` | Filter rows, record results (`ExecutionResultDrawer`), inspect attempts (`ExecutionRowDrawer`), confirm/void witness, manage Deviations (`DeviationDetailDrawer`), complete Execution | Layout + `signingAuthState` + `fetchProtocol` + `fetchExecution` | `mayExecute`, `mayWitness`, `mayDecide`, `mayApprove` | **3-decimal rounding** (`ExecutionRowDrawer`); **`isAwaitingWitness` ignores `witness_required`**; **crimson `Deviasi` tab shows total instead of open count**; stacked `ExecutionRowDrawer` + `ExecutionResultDrawer`; no `J`/`K` or `?selected=` |
| `/runs/[runId]/report` | Laporan Kualifikasi | Approver review of completed Execution, issue Qualification Report, download immutable PDFs | `QualificationReport`, `ReportExport`, `ExecutionFrozenCopy` | Review technical conclusion, stage counts, test step & retest tables, deviations; issue report with `ElectronicSignatureDialog`; copy hash & download PDF (`v3.0.0`) | Layout + `signingAuthState` + `fetchQualificationReport` + `fetchExecution` | `mayApprove` to issue; all signed-in to view/download | **Displays raw DB `retest_deviation_id` instead of `deviation_number`**; prefers `liveRows` over `frozenRows`; lacks AC/observed values/instruments/CAPA preview; `totalSummary` mis-parented under `Referensi Vendor` card |
| `/runs/[runId]/left-out` | Yang tidak dimasukkan | Transparency diagnostic of dropped items and completeness gaps | `DroppedItem`, `CompletenessCheck` | Inspect KPI jump cards, scan dropped items & unquoted disclosures | Layout + `GET /dropped` + `GET /completeness` | Signed-in | API error → `notFound()`; clean `<DataTable>` |
| `/runs/[runId]/eval` | Hasil evaluasi | Synthetic benchmark scores (`k/n`, dev vs held-out split, cost) | `EvalResult` | Verify extraction/coverage/finding accuracy & cost metrics | Layout + `evalApi.GET /evals/{run_id}` | Signed-in | Conflates unscored empty state vs eval API outage; clean `<DataTable>` |

---

## 4. Navigation Structure & Structural Redundancies

```text
(home) Top Header
├── Daftar Equipment (/)  <── DUPLICATE: /equipment (78-line copy; linked by RunContextBar)
│   ├── Dokumen Acuan (/equipment/[eq]/documents)  <── Exits (run) shell with no back-to-run link
│   └── Unggah Draf (/equipment/[eq]/upload)       <── DUPLICATED inline on /draft & /rounds
├── Riwayat Analisis (/runs)
└── Audit Trail (/audit)

(run) Left Sidebar (RunSidebar: 256px expanded | 56px auto-collapsed rail | mobile drawer)
├── ALUR KUALIFIKASI
│   ├── Dokumen Acuan → /equipment/[eq]/documents  [leaves (run) shell!]
│   ├── Matriks & triase → /runs/[runId]
│   ├── Temuan pra-tinjauan → /runs/[runId]/findings
│   ├── Pra-Tinjauan Draf → /runs/[runId]/draft
│   ├── Dokumen & Ronde → /runs/[runId]/rounds
│   ├── Protokol Kualifikasi → /runs/[runId]/protocol
│   ├── Eksekusi & deviasi → /runs/[runId]/execution
│   └── Laporan Kualifikasi → /runs/[runId]/report
└── AUDIT & DIAGNOSTIK
    ├── Yang tidak dimasukkan → /runs/[runId]/left-out
    ├── Hasil evaluasi → /runs/[runId]/eval
    └── Audit Trail → /audit
```

### Identified Navigation & IA Anomalies
1. **Duplicate routes:** `/` and `/equipment` render identical code (`web/src/app/(home)/page.tsx` vs `web/src/app/(home)/equipment/page.tsx`).
2. **Inverted `2xl:` breadcrumb:** `RunContextBar.tsx:85-108` renders `Semua run / Daftar Equipment / TP-201`, falsely nesting the Equipment Registry inside Runs History.
3. **Mobile `<768px` exit dead-end:** Inside `/runs/[runId]/*`, `RunContextBar` hides `/equipment` (`hidden md:inline`) and `/runs` (`hidden 2xl:inline`), and the mobile `RunSidebar` drawer omits both links and leaves `TraceQ` unlinked (`RunSidebar.tsx:444-447`).
4. **Triple upload surface with inconsistent capabilities:** `DraftUploadView` appears on `/equipment/[eq]/upload`, `/runs/[runId]/draft`, and `/runs/[runId]/rounds`, with `demoPresets` omitted on `/upload`.
5. **Context exit without return:** Clicking item #1 (`Dokumen Acuan`) in `RunSidebar` leaves `/runs/[runId]` for `/equipment/[eq]/documents` with only `Kembali ke Daftar Equipment` — zero link back to the run the user just left.

---

## 5. Shared UI Primitives Inventory (`web/src/components/ui/`)

| Primitive | File | Adoption Status | Drift / Issues |
|---|---|---|---|
| `Button`, `buttonClasses` | `ui/ui.tsx` | `110` `<Button>` usages vs `110` raw `<button>` | Raw `<button>` includes legitimate semantic table-ID triggers, filter pills, and close buttons, **but** primary/secondary/cancel action buttons still bypass `<Button>` in `MatrixDrawer`, `ElectronicSignatureDialog`, `ProtocolStatusPanel`, `ProtocolChecklistPanel`, `ExecutionSummaryPanels`, `AuditView` |
| `DataTable` | `ui/ui.tsx` | **`4` usages** (`EvalView`, `LeftOutView`, `RoundsWorkbench` ×2) vs **`17` hand-rolled `<table>`** | Hover selector `[&_tbody_tr:hover_td]:bg-sunken/40` (`ui.tsx:147`) omits `<th scope="row">`, creating split row highlight |
| `PageHeader` | `ui/ui.tsx` | High adoption across `(home)` and `(run)` | `draft/page.tsx:61-65` injects 160-char `EvidenceLabelPill` inside `title` (`<h1>`) |
| `FormControls` (`FieldInput`, `FieldTextarea`, `FieldSelect`) | `ui/FormControls.tsx` | Good adoption (`--color-input-border` 3.57:1 contrast) | Some filter controls (`MatrixTable` status `<select>`) lack visible label |
| `Drawer`, `DrawerNavHeader` | `ui/Drawer.tsx`, `ui/DrawerNavHeader.tsx` | Adopted across Matrix, Draft, Protocol, Execution, Audit | `MatrixDrawer` renders `"0 / N"` when active filter hides selected row; `ExecutionView` stacks `ExecutionRowDrawer` + `ExecutionResultDrawer` at equal `z-50` |
| `SignedOutAlert` vs `signedOutPrompt` | `ui/SignedOutAlert.tsx` vs `runs/signedOut.tsx` | Split across routes | `/` & `/audit` use `SignedOutAlert`; `/runs` & `(run)` layout use `signedOutPrompt` (`EmptyState`); `(run)` layout renders unframed full-bleed without `<header>`/`<main>`/`<h1>` |
| `ElectronicSignatureDialog`, `SignatureBadge` | `components/ElectronicSignatureDialog.tsx`, `SignatureBadge.tsx` | Consistent across all 5 signing surfaces | `ElectronicSignatureDialog.tsx:61` initializes `nowSeconds` to `reauthAuthTime`, flashing stale OIDC reauth as `60 dtk` on initial paint |
| `PdfCitationModal` | `components/PdfCitationModal.tsx` | Lazy-mounted across Matrix, Findings, Draft, Protocol | Clean and functional (`04-pdf-modal-1366.png`); keep as-is |
