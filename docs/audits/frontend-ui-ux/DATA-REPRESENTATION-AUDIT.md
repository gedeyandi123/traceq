# Data Representation, Semantics & Integrity Audit (`web/`)

**Audit Date:** 2026-12-01
**Risk Level:** **HIGHEST-RISK AREA (`1.5 / 4`)** — In a GMP equipment qualification system (CPOB / 21 CFR Part 11 / EU GMP Annex 11), a misleading number, wrong deviation ID, or mismatched witness count is a regulatory integrity defect, not a cosmetic flaw.

---

## 1. Critical Data Correctness Defects (P0 / P1)

### DATA-01 [P0] — Silent 3-Decimal Rounding Contradicts Exact `Decimal` Backend Judgment & UI's Own `noRounding` Notice
- **Evidence:**
  - `web/src/components/RequiredObservedUnit.tsx:13`: `const numberFormat = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 3 });`
  - `web/src/components/ExecutionRowDrawer.tsx:30`: `const numberFormatter = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 3 });`
  - **Backend truth (`src/traceq/execution/results.py:491-542`):** `judge()` compares exact `Decimal(repr(val.value))` with zero rounding.
  - **UI self-contradiction (`ExecutionSummaryPanels.tsx:37` + `web/messages/id.json` `execution.limits.noRounding`):** Explicitly promises practitioners: *"Angka dibandingkan secara eksak tanpa pembulatan (termasuk rentang eksklusif dan pita toleransi)."*
- **Concrete Failure Scenario:** A purified-water TOC/conductivity or analytical-balance step with Acceptance Criterion `≤ 1.000` and recorded Observed Value `1.0004` is judged **`Gagal` (Fail)** by backend `Decimal` math — **yet the UI displays `≤ 1` vs `1` next to a crimson `Gagal` badge**, or rounds `0.0004` to `0`.
- **Fix:** Create one shared `formatExactDecimal(value, locale = "id-ID")` utility (using `maximumFractionDigits: 20` or decimal-string preservation) and replace both `maximumFractionDigits: 3` formatters. Add unit tests for `0.0004`, `1.0004`, negative values, and large numbers.

### DATA-02 [P0/P1] — Execution `"Menunggu Saksi"` Filter Ignores `witness_required` Flag
- **Evidence:**
  - `web/src/components/ExecutionRowsTable.tsx:23-29`:
    ```ts
    function isAwaitingWitness(r: ExecutionRowView): boolean {
      if (r.kind !== "test_step" || r.attempts.length === 0) return false;
      const last = r.attempts[r.attempts.length - 1]?.latest;
      if (!last) return false;
      const activeConfirmations = (last.witness_confirmations ?? []).filter((w) => !w.voided);
      return activeConfirmations.length === 0;
    }
    ```
  - **Backend truth (`src/traceq/execution/completion.py:124`):** `if not r.test_step.witness_required: continue`.
  - **Same-screen contradiction:** `CompletionChecklistPanel` (`ExecutionSummaryPanels.tsx:305-341`) shows the backend's `blockers.unconfirmed_witness_rows.count`, while the `"Menunggu Saksi"` filter pill directly below it counts **every** unconfirmed test step — even those with `witness_required === false`.
- **Fix:** Add `if (!r.test_step?.witness_required) return false;` to `isAwaitingWitness`, and ensure `ExecutionRowDrawer.tsx:406` does not display *"Belum dikonfirmasi saksi"* as a missing action when `witness_required` is false.

### DATA-03 [P0/P1] — Qualification Report Displays Raw Postgres `deviations.id` Instead of `deviation_number` + Live-Over-Frozen Precedence
- **Evidence:**
  - `web/src/components/QualificationReportWorkbench.tsx:538-543`: passes `devId: a.retest_deviation_id ?? 0` into `t("retestLink")` (`"Percobaan #{attempt} (Deviasi #{devId})"`), while line `586` displays Deviations using `#{d.deviation_number}`. Once the database holds >1 Execution, `deviations.id` (global autoincrement PK) diverges from `deviation_number` (per-execution `#1`, `#2`, ...), breaking cross-reference traceability right on the Qualification Report screen.
  - `web/src/components/QualificationReportWorkbench.tsx:139-145`: reads `liveRows` before `frozenRows` for `testStepRows`, while preferring `frozen_copy.deviations` for `deviations`. A Qualification Report attesting to `execution_copy_hash` should consistently prefer `frozen_copy` when present.
- **Fix:** Build `new Map(deviations.map((d) => [d.id, d.deviation_number]))` for retest link formatting, and prefer `execution.frozen_copy.rows` before live `execution.rows`.

### DATA-04 [P1] — Crimson `Deviasi` Tab Badge Shows *Total* Deviations Instead of *Open* Count
- **Evidence:**
  - `web/src/components/ExecutionView.tsx:343-351`: Turns the tab pill crimson (`bg-fail-soft text-fail`) with `AlertTriangle` when `openDeviationsCount > 0`, **but prints `{execution.deviations.length}`** (total, including closed deviations).
  - Contradicts `RunSidebar` (`layout.tsx:42-44`), `EquipmentRegistryView.tsx:378-383`, and `docs/DESIGN.md` §2.2 & §4, all of which specify the **open** deviation count.
- **Fix:** Render `{openDeviationsCount}` in the crimson alert pill (or `"{openDeviationsCount} terbuka / {execution.deviations.length}"` when closed deviations also exist).

### DATA-05 [P1] — `MatrixTable` & `MatrixDrawer` Silently Drop `site_only` & `transport_sensitive` GMP Flags
- **Evidence:** `web/src/api/schema.ts:3090, 3092` defines `site_only: boolean | null` and `transport_sensitive: boolean | null` on `MatrixRow`. Backend `src/traceq/requirements/coverage.py:255` and `evidence.py:423-465` use them as deterministic rules forbidding `covered_by_vendor` from FAT-only evidence. Zero `.tsx` files read either field.
- **Fix:** Display explicit `Sensitif transportasi` / `Hanya di lokasi` indicators in `MatrixDrawer` (and optionally a subtle tag in `MatrixTable`).

### DATA-06 [P1] — `/report` Omits Acceptance Criteria, Observed Values, Instruments & Investigation/CAPA Before Approver Signature
- **Evidence:** `QualificationReportWorkbench.tsx:485-561` displays only requirement ID/text, stage/witness, attempt count, and Pass/Fail — omitting the exact values and CAPA details that the `v3.0.0` PDF exports and that the Approver's signature binds via `execution_copy_hash`. Also `totalSummary` (`lines 218-231`) is mis-parented as the subtitle of the `Referensi Vendor` KPI card instead of the overall summary header.
- **Fix:** Surface AC, final Observed Value, Instruments, and Investigation/CAPA (inline or expandable detail row) from the already-loaded `execution` prop, and move `totalSummary` into the summary header bar.

---

## 2. Secondary Data Semantics & Formatting Issues (P2 / P3)

| ID | Severity | Location | Defect | Fix |
|---|---|---|---|---|
| **DATA-07** | P2 | `RoundsWorkbench.tsx:418-423` | Passes `{ prevNumber: 0 }` when `data.diff === null`, rendering phantom **`"Diff Lintas-Ronde (vs R0)"`** on Round 1 (`02-rounds-1440.png`). *(Verified: line `475` `findings_persisted - findings_persisted_changed` is mathematically accurate against `src/traceq/rounds/diff.py:150-151`.)* | Use neutral heading `"Diff Lintas-Ronde"` without `(vs R0)` when `data.diff === null`. |
| **DATA-08** | P2 | `RequiredObservedUnit.tsx:204-214` | Detailed top `"Teramati"` summary box always selects `row.evidence[0]`, even if `evidence[1]` is `fail` or `ambiguous`. | Sort/pick summary evidence by severity precedence: `fail` > `ambiguous` > `pass`. |
| **DATA-09** | P3 | `EquipmentVaultView.tsx:200, 1015-1016` | Renders US currency `$0.00` (`02-vault-1440.png`) and `.toFixed(1)` (dot decimal), while `EvalView.tsx:13` renders `0,039 USD` (`id-ID` comma decimal). | Format Vault USD estimates and MB sizes via `Intl.NumberFormat("id-ID")`. |
| **DATA-10** | P3 | `02-matrix-1440.png` vs `02-draft-1440.png` | Mixed unit strings (`tablet/h`, `tablets/h`, `tablet/jam`) appear side-by-side for `URS-TP201-003` across URS prose, Matrix, and Draft comparators. | Confirm with domain owner whether extracted units should stay verbatim (audit fidelity) or carry a normalized unit tooltip. |

---

## 3. KPI, Table & Chart Audit

### 3.1 KPI & Summary Cards
- **Equipment Registry (`/`):** Shows lifecycle badges (`Ronde Terakhir`, `Protokol Terakhir`, `Eksekusi Terakhir`, `Laporan Kualifikasi`, `Rekualifikasi Berikutnya`). Meaningful and operational — **do not add generic executive KPI cards above it**. Only caveat: `0 dok. acuan` misleads on corpus-imported Equipment.
- **Matrix & Findings progress counters (`0/38 usulan sudah diputuskan`):** Accurate, explicit denominators, clear operational decision value.
- **Qualification Report stage cards (`/report`):** `IQ`, `OQ`, `IQ/OQ (Belum Dipisah)`, `Referensi Vendor` are meaningful, **except** `totalSummary` is incorrectly nested inside the 4th card (`Referensi Vendor`).
- **Eval metrics (`EvalView`):** Honestly reports `k/n` splits (dev vs held-out), never claims compliance or inflated percentages. Only gap: conflates "not yet evaluated" with "eval API unavailable".

### 3.2 Tables (`21` Total: `4` `<DataTable>`, `17` Raw `<table>`)
- **Strengths:** Semantic `<table>` HTML (correctly NOT misusing `role="grid"`), `tabular-nums` applied consistently on IDs/values/timestamps, GMP-safe `ambiguous` precedence (`fail` always overrides `ambiguous` in `RequiredObservedUnit`).
- **Gaps:**
  1. `17/21` tables bypass `<DataTable>`, drifting in padding, header tint, and border styles.
  2. `<DataTable>` (`web/src/components/ui/ui.tsx:147`) uses `[&_tbody_tr:hover_td]:bg-sunken/40` and omits `th`, leaving `<th scope="row">` unhighlighted on hover.
  3. Zero tables support text search, column sorting, or sticky headers. (Virtualization is **not** needed at ~10–50 rows; revisit only if measured DOM/INP degrades on >300-row datasets.)
  4. `AuditView` table leaves a blank `<th>` above `Detail JSON` (`02-audit-1440.png`).

### 3.3 Charts & Visualizations
- TraceQ intentionally uses **zero** charting libraries (only compact inline progress/score bars in `EvalView`).
- **Verdict:** **Correct decision — do NOT add Recharts, ECharts, or decorative dashboard charts.** GMP qualification review is an item-by-item evidence verification workflow where tables, structured Required-vs-Observed units, and PDF citations outperform charts.

---

## 4. Data Trust, Provenance & Timezone Conventions

- **Timestamps (`web/src/lib/formatWhen.ts`):** Properly stores UTC in Postgres and formats display timestamps in `WIB` (`Asia/Jakarta`, configurable via `NEXT_PUBLIC_TRACEQ_TIMEZONE` to `WITA`/`WIT`/`UTC`), while Execution calibration due date explicitly labels `Kedaluwarsa kalibrasi (UTC)` to match backend `database_utc_date` validation. **Verified strong.**
- **Signature & Hash Provenance (`SignatureBadge`):** Neutrally labels matching hashes `"Hash cocok"` (never green `"Terverifikasi"`), honestly separating tamper-evidence from regulatory approval. **Verified strong.**
- **Provenance Gaps to Close:**
  1. Distinguish corpus-imported `document_versions` from Vault uploads (`DATA`/`P1-1`).
  2. Ensure `/report` reads `frozen_copy` consistently over live rows (`DATA-03`).
  3. Surface `site_only` and `transport_sensitive` flags so AI Coverage provenance is transparent (`DATA-05`).
