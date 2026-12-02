# TraceQ Web UI/UX Design Guide (`docs/DESIGN.md`)

Single source of truth for the visual system, information architecture, and regulated data-presentation rules of `web/` under [ADR 0014](adr/0014-web-ui-architecture-tailwind-v4-radix-and-design-system.md).

## Quick Reference (Read First, Jump to Section as Needed)
- **Theme & CSP:** Light-only *Precision Clinical Slate-Teal*; 100% self-hosted/offline (`@fontsource-variable/inter`), zero external CDNs.
- **Tokens & Guards:** `@theme` + `--color-*: initial` in `web/src/app/globals.css`; enforced by `web/src/colour-literals.test.ts` and `web/src/boundaries.test.ts`.
- **Typography & Data:** Min `11px` (`text-[10px]` forbidden); `tabular-nums` on IDs/values/counts/timestamps; UI timestamps in WIB (`formatWhen.ts`), DB/calibration inputs UTC; match backend `Decimal` precision; never swallow `401`/`5xx` into `404`.
- **Status & Evidence:** Never colour-only (pair icon/shape + Indonesian label); `fail` always overrides `ambiguous`; signature `"Hash cocok"` stays neutral (never green); never use raw `"Draft"` (use `Sedang Disusun`).
- **Primitives & A11y:** Always reuse `components/ui/` (`Button`, `DataTable`, `FormControls`, `Drawer`, `Alert`, `EmptyState`, `ElectronicSignatureDialog`); real `<button>`/`<Link>` row triggers; Radix native `Esc`; `J`/`K` shortcuts via `useTriageKeyboardNav`.
- **Section Index:** §1 Philosophy (`#1`) · §2 Tokens & Typography (`#2`) · §3 IA, Sidebar & Primitives (`#3`) · §4 Screen Anatomy (`#4`) · §4a Evidence Labels (`#4a`) · §5 Data & Mutations (`#5`) · §6 A11y & Verification (`#6`).

---

## 1. Design Philosophy & Non-Negotiables

- **Aesthetic direction:** *Precision Clinical Slate-Teal* — calm, high-contrast, light-theme-only enterprise workbench optimised for QA, Validation, and GMP review.
- **3-second orientation:** Every workspace screen immediately communicates: (1) current qualification stage, (2) active blockers (`Konflik`, `Celah`, open Deviations, undecided items), and (3) the single primary next action.
- **Hard domain boundaries:**
  - **100% self-hosted / offline:** Zero external CDNs; `@fontsource-variable/inter` bundled via `next/font/local`.
  - **AI is advisory only ([ADR 0002](adr/0002-ai-advisory-only.md), [ADR 0009](adr/0009-non-critical-human-in-the-loop-under-draft-annex-22.md)):** Proposals never auto-decide; human roles (`deciding`, `approving`, `executing`, `witnessing`, `read-only`) and Audit Trail integrity are preserved.
  - **WCAG 2.1 AA (≥ 4.5:1):** Colour is never the sole indicator of status; every status pill/badge pairs colour with an icon/shape and explicit Indonesian text label.

---

## 2. Token System & Surface Layering

Declared in `web/src/app/globals.css` inside `@theme` with `--color-*: initial` (plus explicit `white`, `black`, `transparent`, `current`). Arbitrary hex/rgb/oklch literals in `.tsx` or `.css` outside `@theme` are forbidden (`web/src/colour-literals.test.ts`).

### 2.1. Three-Tier Surface Layering
| Token | Value | Usage |
| :--- | :--- | :--- |
| `--color-canvas` | `#f4f6f8` | App background, sidebar rail, page backdrop |
| `--color-surface` | `#ffffff` | Primary cards, data tables, drawers, modals (`1px solid #d8e0e8`) |
| `--color-sunken` | `#edf1f5` | Evidence blocks, verbatim PDF quotes, audit metadata |
| `--color-border` | `#d8e0e8` | Hairline dividers and card/table borders |
| `--color-input-border` | `#7a899c` | WCAG 1.4.11 (≥ 3:1) borders on form inputs, selects, and textareas (`FormControls.tsx`) |
| `--color-ink` | `#0f172a` | Primary text and headings |
| `--color-ink-muted` | `#475569` | Secondary labels, timestamps, metadata |

### 2.2. Brand, Accent, & Semantic Status Tokens
- **Primary Teal:** `--color-accent: #0f766e`, hover `--color-accent-hover: #115e59`, subtle tint `--color-accent-soft: #f0fdfa`.
- **Coverage Classes (6):** Distinct foreground/background/border token triples for `Dicakup vendor`, `Sebagian`, `Hanya di lokasi`, `Celah`, `Konflik`, and `Belum dinilai` (each paired with a leading shape/icon).
- **Execution & Deviation Statuses (Step 5b):**
  - Execution Result: `Pass` (emerald), `Fail` (crimson), `Ambiguous / Needs Confirmation` (amber, only when not `Fail`).
  - Deviation Status: `Open` (crimson `fail` consistently across `DeviationStatusBadge`, `RunSidebar`, `ExecutionView` tab count, and `EquipmentRegistryView`), `Submitted` (sky `info`), `Closed` (emerald `pass`).

### 2.3. Typography
- **Font family:** `--font-inter` (`@fontsource-variable/inter`) with system fallback `"Segoe UI", system-ui, sans-serif`.
- **Minimum readable scale:** Micro metadata/table headers/compact chips stay at `11px`–`12px` (`text-[11px]`/`text-xs`); **`text-[10px]` is forbidden** across `web/src/`.
- **Numeric discipline:** `font-variant-numeric: tabular-nums` is mandatory on all URS/step IDs (`URS-…`), measured values, tolerances, `k/n` counts, and timestamps.
- **Display timestamps vs UTC storage:** Every UI timestamp (`formatWhen.ts`) defaults to **WIB (`Asia/Jakarta`)**, configurable via `NEXT_PUBLIC_TRACEQ_TIMEZONE` and `NEXT_PUBLIC_TRACEQ_TZ_LABEL` (automatically mapping `Asia/Jakarta` → `WIB`, `Asia/Makassar` → `WITA`, `Asia/Jayapura` → `WIT`, `UTC` → `UTC`, or `timeZoneName: "short"`). Database timestamps remain UTC.
- **Heading hierarchy:** Strict `h1` → `h2` → `h3` per screen (no skipped levels, no headings inside `<summary>`).

---

## 3. Information Architecture & Layout Shell

- **Route Groups (zero double header):**
  - `(home)` for `/` (Equipment Registry with `+ Daftarkan Equipment`), `/runs` (`Riwayat Analisis`), `/equipment/[equipment]/documents` (Reference Document Vault & Analysis trigger), `/equipment/[equipment]/upload` (Draft upload, Step 6 epic #375), `/audit` (Read-only Audit Trail, #458), and `/signin` with shared header navigation (`HomeNavLinks`: `Daftar Equipment` / `Riwayat Analisis` / `Audit Trail` with `aria-current="page"` active highlight and a clean 2-row sub-bar on `<640px` without horizontal scrollbars).
  - `(run)` with `web/src/app/(run)/runs/[runId]/layout.tsx` for full-viewport run workspaces without a nested `1440px` outer wrapper.
- **Deduplicated Server Fetching:** Per-endpoint `React.cache` fetchers (`fetchRun`, `fetchDecisionCounts`, `fetchRounds`, `fetchProtocol`, `fetchExecution`, `fetchQualificationReport`, `fetchEquipmentList`, `fetchEquipmentVault`, `fetchDemoPresets`, `fetchAuditTrailServer`) shared between layout and pages. All mutations call `revalidatePath(\`/runs/\${runId}\`, "layout")` so sidebar counts update immediately.
- **Persistent Collapsible Left Sidebar (`bg-canvas`):**
  - `256px` (`w-64`) expanded on desktop (`motion-reduce:transition-none`); auto-collapses to a `56px` icon-rail when a right drawer opens at `1366px`; becomes a slide-over drawer at `<1024px` (`390px`). Compact status pills (`Opsional`, `R1`, `Disusun`/`Disetujui`, `Berjalan`/`Selesai`) carry full `title`/`aria-label` (e.g. `Sedang Disusun`) so workflow labels never truncate at `1366px`/`1440px`.
  - **Alur Kualifikasi** (unnumbered; `Pra-Tinjauan Draf` stays visible with an `Opsional` pill when `run.review_package == null`):
    - `Dokumen Acuan` (`/equipment/[equipment]/documents`) — direct link to the Equipment's Reference Document Vault
    - `Matriks & Triage` (`/runs/[runId]`) — undecided/changed coverage badge (`fetchDecisionCounts`)
    - `Temuan Pra-Tinjauan` (`/runs/[runId]/findings`) — undecided badge
    - `Pra-Tinjauan Draf` (`/runs/[runId]/draft`) — always visible (`Opsional` pill when `run.review_package == null` with inline PDF upload; undecided findings badge when attached)
    - `Dokumen & Ronde` (`/runs/[runId]/rounds`) — compact current round badge (`R1`/`R2`, tinted by status)
    - `Protokol Kualifikasi` (`/runs/[runId]/protocol`) — compact status badge (`Disusun` / `Diajukan` / `Disetujui` / `Ditarik`)
    - `Eksekusi & Deviasi` (`/runs/[runId]/execution`) — compact status badge (`Berjalan` / `Selesai`) & crimson open Deviation count ([ADR 0013](adr/0013-execution-results-judged-by-code-deviations-opened-by-code.md))
    - `Laporan Kualifikasi` (`/runs/[runId]/report`) — Qualification Report preview, approver issue form & immutable PDF exports (Step 7)
  - **Audit & Diagnostik:** `Yang Tidak Dimasukkan` (`/left-out`) · `Hasil Evaluasi` (`/eval`) · `Audit Trail` (`/audit`).
- **Compact Sticky Context Bar (`48px`):** Non-wrapping breadcrumb (`Daftar Equipment / TP-201`, expanding `Semua run /` and review-package pill at `2xl:` so `TP-201` never clips at `1366px`), signed-in persona `SessionMenu` (`lib/persona.ts`, supporting `EXECUTING_ROLE` alongside deciding/approving/witnessing/read-only and hiding the redundant sign-in CTA on `/signin`), and one blocker-aware `nextAction` CTA (`Ke Temuan`, `Ke Draf`, `Ke Ronde`, `Ke Protokol`, `Ke Eksekusi`, `Ke Laporan` — `soft` while open blockers remain on the current screen, `primary` when clear or stage-ready).
- **Shared Primitives & A11y:** `Button` & `buttonClasses` (`primary`/`secondary`/`soft`/`quiet`/`danger`, `sm`/`md`, `rounded-md`), `PageHeader` (`home`/`run`), `DataTable` (`dense`/`comfortable`), `FormControls` (`FieldInput`/`FieldTextarea`/`FieldSelect` with `--color-input-border` 3.57:1 and no `focus:outline-none`, used across all forms including `ExecutionResultDrawer`), `DrawerNavHeader`, `WitnessBadge`, `EvidenceLabelPill`, `SignedOutAlert` (OIDC-aware), `CopyHashButton` (`aria-live="polite"`), `Alert` (optional `children`), `RouteErrorView`, `Drawer` (`size="md" | "wide"` up to `760px` with `onCloseAutoFocus` focus restoration across Matrix, Draft, Protocol, and Execution drawers), `useTriageKeyboardNav` (`J`/`K`), lazy-mounted `PdfCitationModal`, `ElectronicSignatureDialog` (owned Radix `Dialog` for Step 8 signing with honest Indonesian ADR 0007 notes), `SignatureBadge`, and `@media (prefers-reduced-motion: reduce)` support.

---

## 4. Screen Anatomy & Hybrid Interaction Patterns

| Screen | Pattern | Key Rules |
| :--- | :--- | :--- |
| **Daftar Equipment (`/` & `/equipment`)** | Lifecycle Registry Table + Modals | Primary landing route (`/`): authenticated (`401` → OIDC-aware `SignedOutAlert`); renders registered Equipment (including 0-run Equipment) with `+ Daftarkan Equipment` & `Ubah Info` (append-only `equipment_events` with Reason for Change), optional demo preset CTA when `GET /demo/presets` is enabled, Vault doc count & `URS siap` badge, `Kelola Dokumen & Analisis` link, plus latest Round, Protocol, Execution (+ crimson open-deviation badge), Qualification Report conclusion, and `next_requalification_date`. |
| **Vault Dokumen Acuan (`/equipment/[equipment]/documents`)** | Upload Form + Revision History + Analysis Trigger | Upload URS/vendor PDF/XLSX documents (`doc_id` + auto-incrementing `rev`), inspect revision history (sizes & USD estimates formatted via `Intl.NumberFormat("id-ID")`), display a corpus provenance banner when runs exist from corpus import while Vault uploads are empty, and trigger `Jalankan Analisis` (`POST /equipment/{equipment}/vault/analyze`) with background job polling, cancel queued job, and direct transition to the resulting Run. |
| **Riwayat Analisis (`/runs`)** | Clean Data Table | **Authenticated (`401` → OIDC-aware `SignedOutAlert`) without N+1 API calls** (renders only `listRuns` fields: equipment name primary; `created`/`model`/`mode`/`run_id` secondary metadata). |
| **Matriks (`/runs/[runId]`)** | Compact Scannable Table + Right Slide-Over Drawer (`560–640px`) | Single consolidated filter toolbar (`Semua` + 6 clickable coverage toggles + client-side text search + visible `"Status keputusan:"` select + legend), 4 columns (`whitespace-nowrap` ID trigger, `site_only` & `transport_sensitive` GMP tags), URL `?selected=URS-...`, `DrawerNavHeader` Prev/Next (never `"0 / N"`) + dirty-form guard on both row & filter changes + `useTriageKeyboardNav` (`J`/`K`), Required vs Observed side-by-side (`fail > ambiguous > pass` priority, non-truncating `Ambigu` chips). |
| **Temuan (`/findings`)** | Grouped Master-Detail Split-Pane (Opsi B) | Separates *Temuan Pemeriksaan (Aturan Deterministik)* (teal accent badge, never green `pass`) vs *Temuan AI (Saran)* and *Dokumen yang Tidak Ada*, with 1-click triage filters (`Belum diputuskan`, `Aturan`, `AI`) and right inspection/decision workspace. |
| **Pra-Tinjauan Draf (`/draft`)** | Empty-State Upload OR Compact Ordered Table + Drawer (Opsi A) | Always reachable from `RunSidebar`: when `run.review_package == null`, renders an oriented empty-state + inline `DraftUploadView` (ADR 0001 notice, `devOnly` pill, PDF picker, optional demo preset draft buttons when enabled, and *"Buka Hasil Pra-Tinjauan (Run Terbaru)"* CTA on completion). When attached, preserves draft step order in a compact table with `EvidenceLabelPill` (`devOnly`/`notReviewed`), deduplicated vendor comparator prefixes, slide-over drawer with `onCloseAutoFocus` & `useTriageKeyboardNav`, clickable `PdfCitationButton` links, *"Temuan tentang seluruh dokumen"* below, and a collapsible *"Unggah Revisi Draf Berikutnya (PDF)"* panel. |
| **Unggah Draf (`/equipment/[equipment]/upload`, epic #375)** | Notice + Upload Form + Job Table | Reached from the *"Unggah draf"* link of the Equipment Registry; needs the deciding role for that Equipment. Always-visible warn `Alert` *"Hanya data sintetis"* (Mode Cloud sends text to an external provider, ADR 0001) above one file input (`FormControls`, PDF only, limits line *"Maksimal {mb} MB dan {pages} halaman"*) and a primary *"Unggah"* `Button` (Lucide `Upload`, label becomes *"Mengunggah…"* while busy), plus `EvidenceLabelPill` (`devOnly`). Rejections show a `fail` `Alert` (`role="alert"`) with the localised reason. **States:** *empty* (`EmptyState` *"Belum ada unggahan"*); *processing* (job row pill with leading icon: `Antre` info / `Berjalan` warn, polled every 2 s, `Rev n`, hash prefix, page count, and *"diputar ulang dari rekaman, tanpa biaya langsung"* when no live budget is held); *failed* (`Gagal` fail pill with icon); *done* (`Selesai` pass pill with icon and *"Buka draf"* / *"Buka ronde tinjauan"* links). Page-level states: OIDC-aware `SignedOutAlert`, forbidden, *"Unggahan tidak aktif"*, unavailable. |
| **Dokumen & Ronde (`/rounds`, Step 6)** | Tabbed Workbench + Active Round Strip + Radix Modal | Compact active-round status strip (`R{n}`, `RoundStatusBadge`, quick *"Tutup ronde"* CTA) above 3 tabs defaulting to *Ronde Tinjauan & Diff* (*Ronde Tinjauan & Diff*, *Versi Dokumen* with localised `Korpus` source label & accurate non-PDF preview label, *Ekspor Laporan*); cross-round diff summary with `EvidenceLabelPill` (`devOnly`) and per-finding state list *Temuan yang perlu dilihat dulu*; Radix Confirmation Modal *"Tutup ronde"* (`returned_for_revision` requires Reason for Change, ADR 0007 notice, `useActionState` + dirty-form guard); auth-forwarding PDF download (`/api/rounds/{roundId}/exports/{exportId}/pdf`). |
| **Protokol Kualifikasi (`/protocol`)** | Compact Table + Slide-Over Drawer + Radix Tabs | Header `Protokol Kualifikasi (IQ/OQ)` and status `Sedang Disusun` (never raw `"Draft"`). Explicit source badge (`Sumber: Draf Eksternal Rev {n} (Hibrida)` vs `Sumber: Disusun dari Matriks`). 2-card `StartForm` inside `EmptyState` (*Dari Draf Eksternal yang Ditinjau (Hibrida)* with `#245` `EvidenceLabelPill`s vs *Susun Baru dari Matriks* + link to `Pra-Tinjauan Draf` when no draft is attached). Non-sticky collapsible submission checklist; destructive *"Tarik protokol"* and permanent *"Setujui protokol"* inside Radix Confirmation Modals; `409 stale_reference_run` inline alert; post-approval neutral `info` banner with *"Unduh PDF Protokol Disetujui"*. |
| **Protokol dari draf (`/protocol`, epic #375)** | Same screen, extra panels | *"Mulai protokol dari draf yang ditinjau"* starts a Protocol pinned to a draft revision. `DraftSourcePanel` & `StartForm` display the `devOnly` + `awaitingPractitioner` (`#245`) pills (not repeated per row in `ProtocolRowsTable`), while each unreviewed finding displays `notReviewed`. A source panel (*"Sumber: draf protokol"*: document, rev, hash) states the pin; when a newer revision exists a warning says the Protocol does not follow it and to return or withdraw. Tab *Langkah draf* lists dropped/ambiguous draft steps as *"Belum dapat dipakai"* until mapped or rejected. `409 pinned_behind`, `stale_draft`, and `uploader_approves` render dedicated inline alerts without losing typed input. |
| **Eksekusi & Deviasi (Step 5b)** | Tabbed Workbench + `FilterBar` + Wide Drawer (`760px`) | Collapsible `CompletionChecklistPanel` with icons (never bare colour dots), single `ExecutionFrozenCopyPanel` above tabs when completed (never duplicated in History tab), Radix `Tabs` (*Baris eksekusi*, *Deviasi* with separate crimson `open` and info-sky `submitted` deviation badges excluding `closed`, *Riwayat & salinan*), 1-click `FilterBar` + client-side text search, stage & `WitnessBadge` pills, compact table + `ExecutionRowDrawer` (`size="wide"`, `onCloseAutoFocus`, `J`/`K` + `?selected=` `pushState`), single active drawer (closes `ExecutionRowDrawer` before opening `ExecutionResultDrawer`), `ExecutionResultDrawer` using WCAG 1.4.11 `FormControls`, dirty-form guards on all 3 execution drawers, and Confirmation Modals for *"Tutup deviasi"* and *"Selesaikan eksekusi"*. |
| **Laporan Kualifikasi (`/report`, Step 7)** | Hybrid Approver Preview + Export Workbench | Technical conclusion badge (`qualified` / `qualified_with_deviations` / `not_qualified`) with total rows & deviations summary in top header bar, per-stage counts (`IQ`, `OQ`, `IQ/OQ (Belum Dipisah)`, `Referensi Vendor`), hybrid Test Steps table showing **Acceptance Criteria** and **final Observed Value** inline plus expandable per-row detail for calibrated **Instruments**, **Observation**, **Investigation**, and **CAPA** bound to `execution_copy_hash`, Retest lineage (mapped to `deviation_number`), Deviations & Witnessing summary, ADR 0007 signature notice titled *"Tanda tangan (ADR 0007)"*, approver issue form (`next_requalification_date` hidden when `not_qualified`), immutable export history (`v3.0.0` PDF enriched with AC, observed values, instruments, investigation & CAPA; `v1.0.0`/`v2.0.0` preserved) with deduplicated signer/`SignatureBadge` cells, `CopyHashButton` & auth-forwarding PDF download. |
| **Masuk (`/signin`, Step 8)** | Dual-Mode Identity Screen | Demo mode renders passwordless persona cards displaying all held role badges (`resolveRoleKeys`) with separated role descriptions matching `SessionMenu` (`identitas demo`, no password field). OIDC mode (`TRACEQ_OIDC_CLIENT_ID` set) renders the Keycloak Authorization Code + PKCE CTA (`/api/auth/login`), keeping `traceq_token` and `traceq_id_token` in `httpOnly`, `sameSite=lax` cookies. |
| **Electronic Signature UX (Step 8)** | `ElectronicSignatureDialog` + `SignatureBadge` | Applied across all 5 signing surfaces: Protocol Submission (`prepared`), Protocol Approval (`approved`), Deviation Closure (`approved`), Witness Confirmation (`witnessed`, including `voided`), and Qualification Report Approval (`approved`). The badge pill is neutral (never green) for a verified signature: a matching hash is not an approval; only failure (red), void and demo use a tone. Displays target summary, `content_hash` preview, `Signature Meaning`, and honest ADR 0007 dynamic label (Demo vs Keycloak OIDC vs pre-Step-8 recorded status). OIDC mode triggers `GET /api/auth/reauth` (`prompt=login&max_age=0&login_hint`), preserves Qualification Report form state (`conclusion_note`, `next_requalification_date`) in `sessionStorage` across redirect, re-opens the dialog with a live 60s countdown from `auth_time` (initialized safely without flashing `60 detik tersisa` when expired), requires explicit 1-click confirmation (no auto-submit), and surfaces `reauth_required` distinctly from `unauthorized`. |
| **Audit Trail (`/audit`, #458)** | Read-Only Keyset Table + JSON Drawer | Authenticated (`401` → signed-out `Alert` + `/signin?next=/audit`); honest ADR 0007 info banner stating append-only DB triggers are active while Phase 3 hash-chain / external verification is not yet built; GET filter bar (collapsible on `<640px`, curated `<FieldSelect>` dropdowns for `Aksi` & `Jenis rekaman`, plus `actor`, `record_id`, `from_at`/`to_at`), `<DataTable>` with localized Indonesian GMP labels (raw technical codes in `title` & `AuditDetailDrawer`), concise human-readable change summaries, explicit `Detail JSON` column header, compact `formatWhen` WIB timestamps (`tabular-nums`), `Drawer` for full `old_value`/`new_value` JSON, and keyset `before_id` pagination. |
| **Diagnostik (`/left-out`, `/eval`)** | Diagnostic Tables & Summary Cards | Shared tokens and typography; remove redundant heading/column duplication. |
| **System States (`loading.tsx`, `error.tsx`, `not-found.tsx`)** | Shared Semantic Recovery Screens | Loading skeletons, localised error boundaries with retry, and localised not-found recovery screens included in redesign scope using shared semantic tokens. |

---

## 4a. Evidence Labels (epic #375)

- **"dev only" (*"Hanya pengembangan"*):** `warn` pill (`border-warn-edge bg-warn-soft text-warn`) on the draft-to-Protocol surfaces and in the Pre-review report; every figure about the loop is k/n on synthetic data.
- **"not reviewed by a practitioner" (*"Belum ditinjau praktisi"*):** `warn` pill beside every finding of `ac_outside_documented_capability`, `unit_error` and `outdated_reference` (draft table, drawer, Protocol row findings); the report carries it in English.
- **"Awaiting the practitioner's answer (#245)" (*"Menunggu jawaban praktisi (#245)"*):** `info` pill on the Protocol-from-draft start panel.
- Labels are text pills, never colour alone, use only the semantic tokens of section 2 (no literals, `web/src/colour-literals.test.ts`), and stay light-only, self-hosted and offline (ADR 0014): no CDN, no dark mode. They never claim time or review rounds saved, and never the word "compliant".
- **Signature check:** the badge writes *"Hash cocok"* with a `ShieldCheck` icon in a neutral tone (`text-ink-muted`), never green and never "Terverifikasi": a matching hash says the stored data is unchanged, not that anyone approved it. A failed check keeps `fail` red; "not checked" stays neutral text.

## 5. Data Presentation & Mutation Ergonomics

- **Required vs Observed Comparison:** Displayed together in one structured unit (`Disyaratkan` | `Teramati` + stage without duplicated prefix such as `FAT FAT-M-02` | `Status`).
- **Timestamps & Execution Calibration Date Input:** UI timestamps render in the configured display timezone (default `WIB` / `Asia/Jakarta`), while the Execution instrument calibration due date input keeps its explicit `Kedaluwarsa kalibrasi (UTC)` label to match the backend's `database_utc_date` validation.
- **GMP-Safe `ambiguous` Precedence:** `result === "fail"` (red) **always** takes precedence over `observed_value.type === "ambiguous"`. Only when `result !== "fail"` and `ambiguous` is true does the UI render amber `warn` + warning icon + *"Perlu konfirmasi nilai (ambigu)"* consistently in both the table chip and drawer detail.
- **Inline PDF Citation Viewer:**
  - Triggering a citation runs a `HEAD` pre-check on `/api/runs/{runId}/documents/{docId}/{rev}`.
  - `application/pdf` on desktop (`≥768px`) opens an **`85vw` Modal** with the verbatim quote in the header, `<iframe key={docId+page} src="...#page=N">`, and *"Buka di tab baru"*.
  - `.xlsx`, non-PDF, or mobile (`<768px`) renders a download/open fallback card; `404`/`500` renders a localised error alert (never raw FastAPI JSON).
- **Drawer Form State (`useActionState`):** Forms in drawers/split panes use React 19 `useActionState` + `revalidatePath` with controlled/echoed values so `422`/`409` errors display inline without resetting typed `Reason for Change`. Forms are keyed by item/proposal ID and prompt a dirty-form guard before switching items.

---

## 6. Accessibility, Keyboard Ergonomics & Verification

- **Row triggers:** Use real `<button>` or `<Link>` elements inside the primary ID cell (never `<tr onClick>`), satisfying `jsx-a11y` with zero suppressions.
- **Escape & Dialog stacking:** Rely solely on Radix native `Esc` handling; never attach a competing global `Esc` listener.
- **Triage shortcuts (`J`/`K`):** Disabled whenever focus is inside `input`, `textarea`, `select`, `[contenteditable]`, `[role="listbox"|"menu"|"combobox"]`, or when `Ctrl`/`Cmd`/`Alt` is pressed.
- **Verification gates:** Every PR slice must pass `scripts/verify.ps1 -Mode fast` (+ `npm run build` when `web/` changes, using `css: false` and typed `jsdom` polyfills in `web/src/test/setup.ts`). Run 1 visual/contrast checkpoint at `390px`, `1366px`, and `1440px` per UI epic before opening the final PR to `main`.
