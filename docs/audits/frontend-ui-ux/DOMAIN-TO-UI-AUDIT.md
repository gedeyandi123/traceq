# Domain-to-UI Translation Audit (`web/` vs `src/traceq/` & `GLOSSARY.md`)

**Audit Date:** 2026-12-01
**Domain Context:** Pharmaceutical equipment qualification under CPOB (Indonesian GMP, PerBPOM 7/2024), 21 CFR Part 11 / EU GMP Annex 11 / Draft Annex 22 advisory AI constraints (`GLOSSARY.md`, ADRs `0002`, `0007`, `0009`, `0010`, `0012`, `0013`).

---

## 1. Domain-to-UI Mapping Matrix

| Domain Concept | Business Meaning (`GLOSSARY.md`) | Backend Representation (`src/traceq/`) | UI Representation (`web/`) | User Action & Translation Verdict |
|---|---|---|---|---|
| **Equipment** | One unit of equipment/utility requiring qualification (e.g. `TP-201`) | `equipment` + append-only `equipment_events` | `/` & `/equipment` (`EquipmentRegistryView`) | **Good**, except duplicate route and misleading `0 dok. acuan` when corpus-imported |
| **Reference Documents (Vault vs Corpus)** | Controlled URS, Vendor Docs, VMP/SOP read by analysis | **Two tables:** `vault_documents` (browser uploads) & `document_versions` (corpus imports + draft uploads) | Split across `Dokumen Acuan` (`/equipment/[eq]/documents`) and `Dokumen & Ronde → Versi Dokumen` (`/runs/[runId]/rounds`) | **Severe Mental-Model Split (P1):** Shows `0 dokumen` in Vault and `16 dokumen` in Rounds for the exact same `TP-201` run without explaining why |
| **URS Requirement & Coverage** | Requirement mapped to 1 of 5 Coverage classes (`covered_by_vendor`, `partial`, `site_only`, `gap`, `conflict`) | `MatrixRow` including `site_only: bool`, `transport_sensitive: bool`, `evidence[]`, `design_specs[]` | `MatrixTable` + `MatrixDrawer` + `RequiredObservedUnit` | **Gap (P1):** `site_only` and `transport_sensitive` (deterministic drivers in `coverage.py:255`, `evidence.py:423-465`) are completely invisible in the UI |
| **Proposal & Proposal Decision** | Advisory AI/check output requiring human accept/edit/reject + Reason for Change | `proposal_decisions` (immutable history) | `MatrixDrawer`, `FindingDecisionPanel`, `DraftStepDrawer` | **Strong:** Clearly distinguishes advisory AI vs deterministic rules (`Aturan deterministik`) and enforces Reason for Change on edit/reject |
| **Protocol Draft vs TraceQ Protocol** | External site draft reviewed in Pre-review vs controlled IQ/OQ Protocol assembled in TraceQ (never called `"Draft"` per ADR 0012) | `protocol_draft` (`review_package`) vs `protocols` (`status = draft \| submitted \| approved \| withdrawn`) | `/draft` (`Pra-Tinjauan Draf`) vs `/protocol` (`Protokol Kualifikasi`, status `Sedang Disusun`) | **Terminology Drift (P2):** `13` i18n strings in `web/messages/id.json` still leak raw `"Draft"`, colliding with external Protocol Draft |
| **Review Round & Cross-Round Diff** | One Pre-review pass over a draft revision; diff classifies findings as resolved/persisted/changed/new | `review_rounds`, `rounds/diff.py` | `/rounds` (`RoundsWorkbench`) | **Mostly Strong**, except Round 1 displays phantom `"Diff Lintas-Ronde (vs R0)"` (`RoundsWorkbench.tsx:422`) |
| **Execution Result & Exact Judgment** | Recorded Test Step attempt graded by exact `Decimal` code without rounding (`results.py:491-542`, ADR 0013) | `execution_attempts` + exact `Decimal` comparator | `ExecutionRowsTable`, `ExecutionRowDrawer`, `ExecutionResultDrawer`, `RequiredObservedUnit` | **Critical Defect (P0):** UI rounds displayed numbers to `maximumFractionDigits: 3` while explicitly claiming *"tanpa pembulatan"* |
| **Witness Confirmation** | Independent second-person verification strictly for `witness_required` Test Steps | `witness_confirmations`; `completion.py:124` filters `if not r.test_step.witness_required: continue` | `ExecutionRowsTable` (`Menunggu Saksi` filter) & `CompletionChecklistPanel` | **Critical Defect (P0/P1):** Filter ignores `witness_required`, producing a different count than the blocker checklist right above it |
| **Deviation, Investigation & CAPA** | Failed Result or nonconforming event (`open` → `submitted` → `closed`), closed by independent Approver | `deviations` (`id`, `deviation_number`, `status`, `investigation`, `capa`) | `ExecutionView` (`Deviasi` tab + `DeviationDetailDrawer`) & `QualificationReportWorkbench` | **Defects (P1):** `ExecutionView` crimson badge prints *total* deviations instead of *open*; `/report` cites raw Postgres `retest_deviation_id` instead of `deviation_number` |
| **Qualification Report & Frozen Copy** | Immutable QA report concluding stage status, bound to `execution_copy_hash` and signed by Approver | `qualification_reports` + `execution.frozen_copy` + `v3.0.0` PDF | `/report` (`QualificationReportWorkbench`) | **Gap (P1):** Approver cannot inspect AC, observed values, instruments, or Investigation/CAPA on-screen before signing; table reads `liveRows` before `frozenRows` |
| **Electronic Signature & Separation of Duties** | Cryptographic/demo signature with Meaning (`prepared`, `approved`, `witnessed`) enforcing SoD | `signatures`, OIDC `auth_time` reauth, ADR 0007 | `ElectronicSignatureDialog` + neutral `SignatureBadge` (`Hash cocok`) | **Strong domain modeling**, marred by `ElectronicSignatureDialog.tsx:61` initial-paint countdown flash and `71`-word catch-all `409` conflict error |
| **Audit Trail** | Immutable append-only GMP history for QA/regulatory inspectors | `audit_trail` (`actor`, `action`, `record_type`, `record_id`, `old_value`, `new_value`, `reason`) | `/audit` (`AuditView` + `AuditDetailDrawer`) | **Poor Translation (P1):** Exposes raw English snake_case DB enums, raw actor subjects, truncated JSON strings, and unguided free-text filters |

---

## 2. End-to-End Qualification Workflow Map (Actual vs Friction Points)

```mermaid
flowchart TD
    A["1. Daftar Equipment (/)"] -->|"Click Dokumen Acuan"| B["2. Vault (/equipment/eq/documents)"]
    A -->|"Click TP-201 →"| C["3. Matriks & Triage (/runs/runId)"]
    B -.->|"FRICTION P1-1: Shows 0 docs for corpus runs; no back-to-run link"| C
    C -->|"Decide 38 coverage proposals"| D["4. Temuan Pra-Tinjauan (/findings)"]
    D -->|"FRICTION P2-5: nextAction routes non-draft runs to /rounds instead of /protocol"| E["5. Pra-Tinjauan Draf (/draft)"]
    E -->|"Optional PDF upload / decide draft findings"| F["6. Dokumen & Ronde (/rounds)"]
    F -->|"Close Review Round (R1)"| G["7. Protokol Kualifikasi (/protocol)"]
    G -->|"Prepare + Submit (Preparer) → Approve (Approver, SoD)"| H["8. Eksekusi & Deviasi (/execution)"]
    H -->|"Record Results + Witness + Close Deviations → Complete"| I["9. Laporan Kualifikasi (/report)"]
    I -.->|"FRICTION P1-6 & P0-3: Approver cannot inspect AC/observed/CAPA; raw DB deviation ID"| J["10. Issue Report & Download v3.0.0 PDF"]
```

---

## 3. Deep-Dive Domain Misalignments

### 3.1 The Two-Document-Store Mental-Model Split (`vault_documents` vs `document_versions`)
- **What users expect:** "My Equipment `TP-201` has one set of qualification documents. Step 1 (`Dokumen Acuan`) shows the documents backing this qualification."
- **What actually happens:** On `02-home-1440.png`, `TP-201` displays `0 dok. acuan · 1 run` and `R1 · Terbuka`. Clicking item #1 in `RunSidebar` (`Dokumen Acuan`) navigates out of the run workspace to `/equipment/TP-201/documents` (`02-vault-1440.png`), which shows **"Dokumen Acuan di Vault: 0 — Belum ada dokumen di Vault"** and instructs the user to upload a URS to run analysis. Yet clicking `Dokumen & Ronde → Versi Dokumen` (`02-rounds-1440.png`) reveals **16 active documents** (`URS-TP201`, `DS-TP201`, `FAT-TP201-M`, `SAT-TP201`, etc.) for `TP-201`.
- **Why this happens:** Backend keeps `vault_documents` (browser-uploaded via Vault API) separate from `document_versions` (registered by CLI/corpus import or draft upload).
- **Consequence:** A QA/Validation practitioner reviewing an imported or demo run immediately distrusts the system ("Why did my 16 documents disappear when I clicked Dokumen Acuan?").

### 3.2 Invisible Decision Drivers (`site_only` & `transport_sensitive`)
- **Backend reality:** In `src/traceq/requirements/coverage.py:255` and `src/traceq/requirements/evidence.py:423-465`, `transport_sensitive` and `site_only` are deterministic inputs that prevent FAT-only vendor evidence from producing `covered_by_vendor` (because transport after FAT invalidates factory-only proof for transport-sensitive parameters).
- **UI reality:** `web/src/api/schema.ts:3090, 3092` already delivers `site_only: boolean | null` and `transport_sensitive: boolean | null` on every `MatrixRow`, yet **zero `.tsx` components render them**.
- **Consequence:** When a reviewer sees FAT evidence marked `Lulus` alongside a Coverage proposal of `Sebagian` or `Hanya di lokasi`, they are missing the exact GMP rule flag explaining why FAT cannot be relied upon alone.

### 3.3 Approver Attestation Gap on `/report`
- **GMP mental model:** Under 21 CFR Part 11 / CPOB Annex 7, an Approver applying an Electronic Signature (`approved`) to a Qualification Report must be able to review the exact data bound by `execution_copy_hash` *before* signing.
- **UI reality (`QualificationReportWorkbench.tsx:139-145, 485-561`):**
  1. The Test Steps table shows only requirement ID/text, stage/witness, attempt count, and Pass/Fail — omitting Acceptance Criteria, recorded Observed Values, calibrated Instruments, and Deviation Investigation/CAPA summaries (even though the `v3.0.0` PDF contains all of them and the `execution` prop is already loaded).
  2. Lines `139-145` prefer `liveRows` over `frozenRows` for `testStepRows`, whereas `deviations` prefer `frozen_copy.deviations` — creating a subtle live-vs-frozen mismatch if live data ever differs.
  3. Line `541` renders raw Postgres primary key `a.retest_deviation_id` instead of `deviation_number`.

### 3.4 Conflated Business Constraint Failures (`protocol.errors.conflict`)
- **UI reality (`web/messages/id.json:893`):** A single `71`-word catch-all error string lists 7–8 mutually exclusive reasons why a `409 Conflict` occurred (another protocol already open, wrong status, pinned behind, stale draft, Separation of Duties violation, missing decisions, etc.) instead of telling the user *which* constraint blocked their action.
- **Note:** Dedicated inline alerts already exist for `stale_reference_run`, `pinned_behind`, `stale_draft`, and `uploader_approves` on specific actions, proving the backend can distinguish causes — the fallback catch-all needs decomposition for remaining `409` codes.

### 3.5 Raw Database Internals on `/audit`
- **GMP mental model:** An inspector or QA auditor filters by human-meaningful domain events (*"Persetujuan Protokol"*, *"Penutupan Deviasi"*, *"Keputusan Usulan"*) and reads human-readable before/after changes.
- **UI reality (`02-audit-1440.png`, `AuditView.tsx:103-239`):** Filter inputs are unguided free-text boxes expecting memorized English/snake_case strings (`review round opened`, `decision recorded`, `review_round`, `protocol`), and table cells display raw `demo-0001`, `review_round`, and truncated JSON (`→ {"run_id":"20261201...`).

---

## 4. Cognitive Walkthrough of Critical Workflows (Task-Oriented vs Entity-Oriented)

TraceQ's `(run)` shell is **appropriately task- and stage-oriented** (walking sequentially from Documents → Matrix → Findings → Draft → Rounds → Protocol → Execution → Report). It is **not** a naive CRUD-table entity UI, and does **not** need a new navigation paradigm (no command palette, wizard rewrite, or kanban board needed).

Observed cognitive walkthrough friction points:
1. **Task: "Inspect why `URS-TP201-002` is `Sebagian` and decide."**
   - *Observed:* User scans Matrix, clicks `URS-TP201-002` at `1366×768` → drawer opens cleanly, left sidebar collapses to `56px` icon rail.
   - *Breakdown:* (a) Hovering the `56px` rail shows zero tooltips (`RunSidebar.tsx:319`), so user cannot tell which icon is Findings vs Draft vs Rounds while drawer is open; (b) `transport_sensitive`/`site_only` flags are absent; (c) if user edits a decision, leaves it unsaved, and clicks a coverage filter pill that hides the row, `MatrixTable.tsx:169-176` skips the dirty-form guard and `DrawerNavHeader` displays `"0 / N"`.
2. **Task: "Witness (`Eko`) confirms all pending witness steps on `/execution`."**
   - *Observed (code-verified):* `CompletionChecklistPanel` reports `X` unconfirmed witness steps; user clicks `"Menunggu Saksi"` filter pill directly below.
   - *Breakdown:* `ExecutionRowsTable.tsx:23-29` includes *all* unconfirmed steps regardless of `witness_required`, showing `Y > X` rows. User cannot trust which count is right.
3. **Task: "Approver (`Dewi`) returns a submitted Protocol with a detailed Reason for Change."**
   - *Observed (code-verified):* `ProtocolStatusPanel.tsx:216, 418` uses plain `<form action={...}>` rather than `useActionState`.
   - *Breakdown:* If a `409`/`422` validation error returns, the browser resets the form and **wipes the user's typed Reason for Change**, violating `docs/DESIGN.md` §5.
4. **Task: "Mobile reviewer checks `TP-201` Matrix then returns to `Daftar Equipment`."**
   - *Observed (live Chrome `390×844`, `05-matrix-390.png`, `07-mobile-drawer-390.png`):* User opens hamburger drawer looking for Home / Equipment Registry.
   - *Breakdown:* Neither the header nor the drawer contains any link to `/` or `/runs`, and the `TraceQ` wordmark is non-interactive. User must edit the URL bar or press Back repeatedly.

---

## 5. Open Domain Decisions (Do Not Invent Rules)

1. **Corpus vs Vault unification:** Should CLI/corpus-imported runs stay outside `vault_documents` (explained via UI provenance banner) or populate Vault records?
2. **`open` vs `submitted` Deviation badge semantics:** Does GMP QA want `submitted` (awaiting Approver closure) counted inside crimson `openDeviationsCount`, or split visually (`open` crimson + `submitted` sky)?
3. **Bilingual text policy:** Should English AI rationales and vendor quotes remain untranslated verbatim (preserving audit fidelity to English vendor documents), or be explicitly labelled as English source text?
