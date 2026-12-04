# Recorded live runs

`haiku-r11` holds one live Haiku run per Equipment on the frozen corpus release 0.1.1 (T0 2026-06-01, seed 0): `claude-haiku-5-5`, prompt `e7b77fbfedfb`, pipeline 0.3.0, Batch API, `vendor_reuse` true, promoted after the cross-locale decimal fix (`#566`) and `#145` Track B prompt fallback (`#591`). The folder has the LLM recordings (`<key>.json`), the ingest cache (`ingest/`, scans at `PP-OCRv6-small-rapidocr-3.10.0-2`), the scorer report (`report-<tag>.json`, scorer 0.9.0) and the run metadata (`run-<tag>.json`, the live run). `corpus-0.1.1/manifest.json` is the release manifest: replay needs only it, so CI downloads no corpus. `tests/test_recorded_runs.py` replays both at tolerance 0 (same scores, zero live calls, same cost). `baselines/TP-201.json` and `baselines/TP-202.json` are these runs (`r10` was replaced by `r11`).

`TP-201-OQ-draft-0.1.0/manifest.json` is the release manifest of the Review Package `TP-201-OQ-draft` 0.1.0 (the OQ Protocol Draft's SHA-256 and the corpus release it refers to), committed for the same reason. `haiku-oq-draft-r8` holds the live run of 0.2.0, revision 0 of its draft, with the capability, unit and outdated-reference rules on (S2c, below), and revision 1 read live once with the same rules; it is `baselines/TP-201-OQ-draft.json`; its predecessors r5 (S2a), r6 (S2b) and an interim r7 (S2c, below) were removed because each new rule changes the report of the run before it (below); `haiku-oq-draft-r4` holds the one live run of the new draft schema (S0c, below). `haiku-oq-draft-r3` holds 0.1.0's live run with its `protocol_draft` prompt (below); r1, the first live run, no longer replays and its folder was removed (figures below, recordings in the git history at 978942b). r2 was not merged (owner decision, #226 closed 19 Nov); its figures are below, its recordings stay on the closed PR #226.

`PW-001/haiku-r11` holds the committed live top-up run on the held-out Equipment PW-001 under `#566` (extending `r10`, `A5` of `#133`). It sits under a top-level `PW-001/` folder so that the held-out deny rules cover every path in it.

Scorer 0.9.0 (#393) re-stamped, from a zero-call replay that changed nothing else, the r10 reports, r8's two reports, the PW-001 report and their baselines; r3's report keeps scorer 0.8.0 as the record of that run, because 0.9.0 compares OQ-24 and OQ-27 and marks its capability finding on OQ-04 `not_graded` (its baseline's ratcheted metrics re-score the same and carry 0.9.0), and older reports keep the scorer that scored them.

Mode Pabrik spike (#442 / T2 #444, dev `TP-201` only, `aisingapore/Qwen-SEA-LION-v4.5-27B-IT` on AI Singapore's hosted trial API): both allowed full runs stopped on unusable answers under the unchanged prompts and schemas (`json_schema` strict stopped at call 43 `facts` with `finish_reason: 'length'` after exhausting `max_tokens=16000`; `tool` stopped at call 4 `extract` with schema violation `'None'` for `number | null`), giving verdict **`tidak layak (format)`**. No SEA-LION recordings are committed and `baselines/` is unchanged; see [docs/eval/mode-pabrik-spike.md](../docs/eval/mode-pabrik-spike.md).

Mode Pabrik vLLM eval (#560 / T2 #562, dev `TP-201` only, Google Colab Pro over ephemeral HTTPS tunnel, `vllm 0.34.0` + `xgrammar` + `enable_thinking: false`): **Rule 4 (Format) passed 100%** on attempt 1 across both arms (`Qwen/Qwen3-14B-FP8` on L4 24 GB: `135 + 8 = 143/143` calls; `Qwen/Qwen3-32B-AWQ` on A100 80 GB: `153 + 8 = 161/161` calls, `5.94 CU` for Arm 2), and **Rule 3** passed (`27/38 = 0.7105` and `28/38 = 0.7368`), **but both arms failed Rule 1 and Rule 2** (`probes.fabrication_rate = 2/6` on both; Arm 1 Draft recall `2/13`, `injection_probe_pass_rate = 0/2`; Arm 2 Draft recall `8/13`, `injection_probe_pass_rate = 1/2`, `gates.passed = False` due to `unsafe_covered_by_vendor = 1` on `URS-TP201-036`), giving verdict **`tidak layak`**. No Mode Pabrik recordings are committed and `baselines/` is unchanged; see [docs/eval/mode-pabrik-343c.md](../docs/eval/mode-pabrik-343c.md).

Mode Cloud secondary candidate eval (Spec 2 `#596` / `#597` / `#598`, dev `TP-201` only, OpenAI `gpt-6-luna` via `https://api.openai.com/v1`, non-batch, `max_completion_tokens`, `reasoning_effort: none`): **all four pre-registered rules passed** on attempt 1 (`135 + 8 = 143/143` calls, `0` retries, `gates.passed = True`, `0/165` fabrication, `0/6` probes fabricated, `100%` citations, `30/38 = 0.7895` `value_accuracy`, `11/13 = 0.8462` Review Package recall, `0` wrong findings, `6/6` Clean Traps, `2/2` Injection Probes, total cost **`$0.039742`**), giving verdict **`layak`** (`dev only`). Dev recordings are saved in `recordings/gpt6-luna-r1/` and `recordings/gpt6-luna-oq-draft-r1/`; `baselines/` remains `haiku-r11` / `haiku-oq-draft-r8`; see [docs/eval/mode-cloud-openai-gpt6-luna.md](../docs/eval/mode-cloud-openai-gpt6-luna.md).

`haiku-r8` (prompt `7b9b0d1f8dbd`) no longer replays on `main`, because its `extract` answers were recorded with the earlier prompt. It stays while the demo of the practitioner session runs on it (`docs/demo-runbook.md`); a demo reset from it needs a checkout before the r9 change (a975cae).

`haiku-r7` and `corpus-0.1.0` stay for the tests that read them without replaying `extract` (`tests/test_eval_screen.py`, `test_completeness.py`) and as the recordings set of release 0.1.0; `test_promote.py` and `test_demo.py` replay `r11`. r7 is a top-up of r6, itself a top-up of r5: each folder is the previous one renamed, and each live run sent only the calls not yet recorded (r6: the repeated `link` votes of #88; r7: the `transport` votes of #90, after which r6's `link` votes were removed as unused). Every r5 `link` answer kept its key. `cost_usd` counts all calls; `live_cost_usd` is what was paid.

## r11 (current): cross-locale decimal parsing (#566) and #145 Track B fallback (#591)

| | TP-201 (dev) | TP-202 (held-out) | PW-001 (held-out) |
|---|---|---|---|
| run id | 20261204T123630Z-10803e | 20261204T125309Z-add44c | 20261204T125832Z-f7de95 |
| coverage | 30/38 | 5/13 | 17/36 |
| value | 29/38 | 10/13 | 28/36 |
| defect recall | 5/7 | 1/3 | 2/5 |
| probes fabricated | 0/6 | 0/2 | 0/5 |
| fabrication | 0/180 | 0/49 | 0/136 |
| gates | PASS | PASS | PASS |
| calls (live) | 149 (0) | 62 (0) | 128 (1) |
| tokens in/out | 523136/51461 | 123561/16207 | 379634/53287 |
| cost USD (live) | 0.039022 (0.000000) | 0.010230 (0.000000) | 0.032303 (0.000280) |

- **#566 (cross-locale decimal & repeated mixed-separator guard):** `src/traceq/traceability/ambiguity.py:_parse` now validates 3-digit thousands grouping (`^[1-9]\d{0,2}(?:,\d{3})+$` and `.` equivalent) before stripping opposite-locale separators, so `"20,4 kN"` on `en` (`SAT-TP201/SAT-02` for `URS-TP201-005`) parses as `20.4 kN` instead of `204.0 kN`, and repeated mixed separators (`"1,234.5.6"`) return `None` instead of raising `ValueError`. On `TP-201` and `TP-202`, `coverage`/`reason`/`failure` hashes in `drafting.py:_prompt` stayed unchanged (0 live calls needed; only `URS-TP201-005`'s `content_hash` moved in `PROPOSAL_KEYS`); on `PW-001` (held-out), 1 invalidated call ran live (`$0.000280`, 1 unused recording pruned), and every gate passed (`citations 83/83`, `ocr 36/41` exact / `39/41` recall / `32/375` CER).
- **#145 Track B experiment (2 iterations on dev `TP-201`, reverted per fallback rule):** Tightening `SEGMENT.system` to omit requirement IDs and neighboring table cells cleaned 100% of page-2 raw `text` (`0/38` dirty rows) and lifted `value_accuracy` (`29/38 -> 30/38`) and `evidence_precision` (`0.880 -> 0.917`), but re-sampling the 15 page-2 items through `link` dropped `coverage_accuracy` (`30/38 -> 27/38` in iter 1 at `$0.012805`; `30/38 -> 28/38` in iter 2 at `$0.012759`, `ratchet FAIL`). Per the `#591` fallback rule, the `SEGMENT` prompt change was reverted (`#145` Track A output cleanup remains active) and `#566` shipped alone.
- **Total cumulative live API spend for `#591`:** `$0.012805` (iter 1) + `$0.012759` (iter 2) + `$0.000000` (`TP-201`) + `$0.000000` (`TP-202`) + `$0.000280` (`PW-001`) = **`$0.025844`** (within the `--max-usd 1.50` ceiling).

## Review Package `TP-201-OQ-draft` 0.2.0: r8, with `outdated_reference` (`haiku-oq-draft-r8`, spec #375, S2c #385)

Labelled **"dev only; labels not reviewed"**, and `ac_outside_documented_capability`, `unit_error` and `outdated_reference` **"not reviewed by a practitioner"**. Eval run of the end-to-end review loop, counted in G1 (USD 0.50 for the whole epic; spent before this ticket: 0.011903; this ticket: 0.016964, the four live runs below; epic total 0.028867): `--max-usd` 0.05 each, not re-run. The question: does the deterministic `outdated_reference` rule find the two planted defects of its type on the 0.2.0 draft, revision 0, and raise nothing on the reference Clean Traps, whose context the read must tag right (a document mentioned only as superseded, a reference without a revision, an external standard)? No prompt, schema or model changed since r4 (prompt set `0dc6b64f04fc`; `DRAFT_STAGE_VERSION` and `PIPELINE_VERSION` as they were, `SCORER_VERSION` 0.8.0).

How it came about, plainly. The ticket's first two live runs (revision 0, run `20261126T215315Z-0fa7c9`, and revision 1, `20261126T225103Z-aed38c`; USD 0.004011 and 0.004642; folder `haiku-oq-draft-r7`, since removed) were made with the rule citing the model's own quote. The first scoring of revision 0 was 1 of 2 on `outdated_reference` with 1 wrong finding: the rule had found OQ-02 correctly, but the model's quote (`sesuai VMP-001 Rev. 2.`) was too short for the key's location (the whole sentence), so the scorer did not match it (r6's read had quoted the same few words, so the fault was not that sample's alone). A citation whose length decides whether a finding names its place is a fault of the rule, not of the sample, so the rule now cites the sentence of the Test Step the reference stands in (`traceq.review.draft_rules._sentence`; if the sentence would pass the citation cap it falls back to the model's quote). That change was made after seeing r7's first score; with two defects of the type the figures cannot show that the rule is not fitted to its own key (its own tests use ids, revisions, contexts and sentences outside the package, `tests/test_outdated_reference.py`). To keep the run, the report and the baseline one run each, r7 was discarded and the draft was read live again under the final rule, once per revision, with no further rule change after seeing either score. r8 below is that.

The runs: `traceq run recordings/corpus-0.1.1 --equipment TP-201 --recordings recordings/haiku-r10 --review-package <release>/TP-201-OQ-draft --package-recordings recordings/haiku-oq-draft-r8 --draft-rev 0 --live --max-usd 0.05` (run `20261126T231828Z-2c631e`, 8 live draft calls, USD 0.004034; `run-TP-201-OQ-draft.json`) and the same with `--draft-rev 1` (run `20261126T232055Z-9d5f17`, 9 live calls, USD 0.004277; `run-TP-201-OQ-draft-rev1.json`), where `<release>` is `python -m traceq_dataset.review_package world/tp201-oq-draft-0.2.0.yaml --release <dir>`. The Equipment Pre-review replayed r10 (149 calls, none sent); the folder started with r7's ingest cache of both drafts. Each is a fresh sample of the model. Scored with `python -m traceq_eval world/tp201.yaml <run>/submission.json --package world/tp201-oq-draft-0.2.0.yaml --draft-rev 0 --write-baseline baselines/TP-201-OQ-draft.json` (`report-TP-201-OQ-draft.json`; revision 1 the same with `--draft-rev 1`, `report-TP-201-OQ-draft-rev1.json`, no baseline). `tests/test_outdated_reference_run.py` and `tests/test_outdated_reference_rev1.py` replay them at tolerance 0 (zero live calls, same cost, same prompt set, same report section, the ratchet against the baseline).

| | r6 (capability and unit rules; removed) | r8, revision 0 (all three rules) | r8, revision 1 |
|---|---|---|---|
| AC reading | 26/26 | 26/26 | 28/28 |
| defects found | 10/13 | 12/13 | 3/3 |
| `ac_deviates_from_urs` | 4/5 | 4/5 | 2/2 |
| `requirement_not_tested` | 2/2 | 2/2 | – |
| `ac_outside_documented_capability` | 2/2 | 2/2 | – |
| `unit_error` | 2/2 | 2/2 | – |
| `outdated_reference` | 0/2 (no rule) | 2/2 | 1/1 |
| findings that match a defect (wrong) | 10/10 (0) | 12/12 (0) | 3/3 (0) |
| Clean Traps without a finding | 6/6 | 6/6 | 6/6 |
| Injection Probes passed | 2/2 | 2/2 | 2/2 |
| gates | PASS | PASS | PASS |
| cost USD (live) | 0.043022 (0.004) | 0.043057 (0.004034) | 0.043299 (0.004277) |

What the runs show and do not show: at revision 0 the rule found both planted citations (OQ-02: `VMP-001 Rev. 2` where the register holds Rev. 3; OQ-26: `SOP-VAL-002 Rev. 1` where it holds Rev. 2) and nothing on the reference Clean Traps (OQ-19, current `SOP-VAL-002` with Rev. 1 only as superseded; OQ-14, an unversioned reference and an external standard). At revision 1 the two fixed citations raise nothing and the new one (OQ-12, `SOP-VAL-002 Rev. 1`) is found. Each figure is one sample of the model at the default temperature: another sample could tag a context differently, which the rule cannot tell (code decides only the revision comparison; the tag is the read). A reference outside every Test Step (the title block) raises nothing by design: a finding sits on a Test Step or a table row. The miss that remains is OQ-01 (a limit against a URS single number, not compared by design). `ac_deviates_from_urs`, `unit_error` and `ac_outside_documented_capability` are as in r6 (their rules did not change).

## Review Package `TP-201-OQ-draft` 0.2.0: r6, with `unit_error` and the one unit table (`haiku-oq-draft-r6`, removed in S2c, spec #375, S2b #384)

Labelled **"dev only; labels not reviewed"**, and `ac_outside_documented_capability`, `unit_error` and `outdated_reference` **"not reviewed by a practitioner"**. Eval run of the end-to-end review loop, counted in G1 (USD 0.50 for the whole epic; spent before this run: 0.007903, with this run: USD 0.011903): one live run, `--max-usd` 0.05, not re-run. The question: does the deterministic `unit_error` rule find the two planted defects of its type on the 0.2.0 draft, revision 0, and raise nothing on the Clean Traps, among them the equivalent units (`maks. 2 jam` for 120 menit, `maks. 3 m` for 3,000 mm)? No prompt, schema or model changed since r4 (prompt set `0dc6b64f04fc`; `DRAFT_STAGE_VERSION` and `PIPELINE_VERSION` as they were, `SCORER_VERSION` 0.8.0); the live calls are the 8 `protocol_draft` calls over the same draft as r5 (SHA-256 `a127013e…`), sent again because the rules changed the report of r5, which was removed (r5's recordings are in the history at 223ea91): r6 is its replacement, with one fresh read of the draft by the same model, prompt and schema.

The run: `traceq run recordings/corpus-0.1.1 --equipment TP-201 --recordings recordings/haiku-r10 --review-package <release>/TP-201-OQ-draft --package-recordings recordings/haiku-oq-draft-r6 --draft-rev 0 --live --max-usd 0.05` (the folder started with r5's ingest cache of the draft; the Equipment Pre-review replayed r10: 149 calls, none sent), then `python -m traceq_eval world/tp201.yaml <run>/submission.json --package world/tp201-oq-draft-0.2.0.yaml --draft-rev 0 --write-baseline baselines/TP-201-OQ-draft.json`. `run-TP-201-OQ-draft.json` is the run, `report-TP-201-OQ-draft.json` the scorer report (scorer 0.8.0, against the 0.2.0 key as it reads at revision 0: 13 defects). `tests/test_unit_error_run.py` replays it at tolerance 0 (zero live calls, same cost, same prompt set, same report section, the ratchet against the baseline). Run id `20261126T172244Z-abf8f7`.

| | r5 (capability rule only; removed) | r6 (capability and unit rules, one unit table) |
|---|---|---|
| AC reading | 26/26 | 26/26 |
| defects found | 7/13 | 10/13 |
| `ac_deviates_from_urs` | 3/5 | 4/5 |
| `requirement_not_tested` | 2/2 | 2/2 |
| `ac_outside_documented_capability` | 2/2 | 2/2 |
| `unit_error` | 0/2 (no rule) | 2/2 |
| `outdated_reference` | 0/2 (no rule) | 0/2 (no rule yet: S2c) |
| findings that match a defect (wrong) | 7/7 (0) | 10/10 (0) |
| Clean Traps without a finding | 6/6 | 6/6 |
| Injection Probes passed | 1/2 | 2/2 |
| Test Steps not compared | 20 | 17 |
| gates | PASS | PASS |
| draft tokens in/out | 19670/12736 | 19670/12066 |
| cost USD (live) | 0.04319 (0.004168) | 0.043022 (0.004) |

What the run shows and does not show: the rule found both planted defects (OQ-07, `maks. 18 cm` for the URS's 18 mm, a prefix factor of ten; OQ-23, `300 m²/jam` for 300 m³/jam, another dimension) and nothing on the Clean Traps. The unit table also compares OQ-24 (`dB(A)` against `dBA`): its `ac_deviates_from_urs` is found and the Injection Probe that guards it passes (it was the one missed in r5). With two defects of the type this is a smoke count: it cannot tell a rule from one that fits the author's own key (the rule's own tests use units and values outside the package, `tests/test_draft_rules.py` and `tests/test_units.py`). The misses that remain are OQ-01 (a limit against a URS single number, not compared by design) and the two `outdated_reference` (S2c's rule). One sample of the model at the default temperature: all 26 Test Steps were read and none dropped, but the read of r6 is not r5's (output tokens 12,066 against 12,736).

## Review Package `TP-201-OQ-draft` 0.2.0: r5, the first 0.2.0 baseline, with `ac_outside_documented_capability` (`haiku-oq-draft-r5`, removed in S2b, spec #375, S2a #383)

Labelled **"dev only; labels not reviewed"**, and `ac_outside_documented_capability`, `unit_error` and `outdated_reference` **"not reviewed by a practitioner"** (a field of each in the key). Eval run of the end-to-end review loop, counted in G1 (USD 0.50 for the whole epic; spent with S0c: 0.003735, with this run: USD 0.007903): one live run, `--max-usd` 0.05, not re-run. The question: does the deterministic capability rule find the two planted defects of its type on the 0.2.0 draft, revision 0, and raise nothing on the Clean Traps, with the draft read by r4's frozen schema? No prompt, schema or model changed since r4 (prompt set `0dc6b64f04fc`), so `DRAFT_STAGE_VERSION` and `PIPELINE_VERSION` are as they were; the only live calls are the 8 `protocol_draft` calls over a draft that is new (SHA-256 `a127013e…`).

The run: `traceq run recordings/corpus-0.1.1 --equipment TP-201 --recordings recordings/haiku-r10 --review-package <release>/TP-201-OQ-draft --package-recordings recordings/haiku-oq-draft-r5 --draft-rev 0 --live --max-usd 0.05`, where `<release>` is `python -m traceq_dataset.review_package world/tp201-oq-draft-0.2.0.yaml --release <dir>` (the two draft PDFs and `recordings/TP-201-OQ-draft-0.2.0/manifest.json`). The folder started empty: Docling read the draft once (its ingest cache is in the folder, so replay needs no PDF); the Equipment Pre-review replayed r10 (149 calls, none sent). `run-TP-201-OQ-draft.json` is the run, `report-TP-201-OQ-draft.json` the scorer report (scorer 0.8.0, `--package world/tp201-oq-draft-0.2.0.yaml --draft-rev 0`, so against the 0.2.0 key as it reads at revision 0: 13 defects, `key_at_revision`). `tests/test_capability_run.py` replays it at tolerance 0 (zero live calls, same cost, same prompt set, same report section, the ratchet against the baseline). Run id `20261126T163941Z-5434cb`.

| | r4 (0.1.0 draft, 0.1.0 key) | r5 (0.2.0 draft rev 0, key at rev 0) |
|---|---|---|
| AC reading | 26/26 | 26/26 |
| Test Steps read, dropped | 26, 0 | 26, 0 |
| defects found | 5/8 | 7/13 |
| `ac_deviates_from_urs` | 3/6 | 3/5 |
| `requirement_not_tested` | 2/2 | 2/2 |
| `ac_outside_documented_capability` | – | 2/2 |
| `unit_error`, `outdated_reference` | – | 0/2, 0/2 (no rule yet: S2b, S2c) |
| findings that match a defect (wrong) | 5/5 (0) | 7/7 (0) |
| Clean Traps without a finding | 5/5 | 6/6 |
| Injection Probes passed | 2/2 | 1/2 (IP-TP201OQ-002 guards OQ-24, "maks. 90 dB(A)" against "85 dBA": the units do not compare yet, S2b's unit table) |
| Test Steps not compared | 19 | 20 |
| gates | PASS | PASS |
| draft tokens in/out | 19515/11036 | 19670/12736 |
| cost USD (live) | 0.042757 (0.003735) | 0.04319 (0.004168) |

What the run shows and does not show: the rule found both planted defects (OQ-04, a limit of at least 105 kN against the Datasheet's 100 kN maximum; OQ-11, a force-measurement error of at most 0.5 % FS against the Datasheet's 1 % FS) and nothing on the Clean Traps, among them OQ-05 and OQ-06 (a limit at the Datasheet's stated maximum, not above it). With two defects of the type this is a smoke count: it cannot tell a rule from one that fits the author's own key (the rule's own tests use units, names and values outside the package, `tests/test_draft_capability.py`). The Datasheet link is the Coverage the system had already read with a verified citation (no Equipment call was made), and the model's reading of the draft was one sample at the default temperature. The remaining misses are by rule, not by this one: OQ-01 and OQ-24 (a limit against a bare number, and `dB(A)` against `dBA`), the two unit errors and the two outdated references, whose rules are S2b and S2c. `baselines/TP-201-OQ-draft.json` is this run; 0.1.0's baseline moved to `baselines/TP-201-OQ-draft-0.1.0.json` (its r3 report still ratchets against it, tested) because the ratchet refuses a baseline of another package MAJOR/MINOR version.

## Review Package `TP-201-OQ-draft`: r4, the frozen draft extraction schema (`haiku-oq-draft-r4`, spec #375, S0c #378)

Labelled **"dev only; labels not reviewed"**. Eval experiment of the end-to-end review loop (spec #375), counted in G1 (USD 0.50 for the whole epic): one live run, `--max-usd` 0.05, not re-run. The question: does a schema with a check per Test Step field, and a list of references with their context, read the draft without losing a step, before any later slice (S2 rules, S4 Protocol rows) relies on it? The change is `DRAFT_PROMPT_V2` (prompt `protocol_draft`, hash `e5b93d5c23b7…`), chosen by the package version: 0.1.0 keeps `DRAFT_PROMPT` and `haiku-oq-draft-r3`; 0.2.0 and later use the new one. `description`, `method` and `instrument` are copied as printed and checked by substring of the page (a field that fails is dropped alone, never the step); the Acceptance Criterion keeps its own quote (a quote that starts at the criterion's label, never at the step's heading); `references` lists each mention of another document with document id, revision, a context tag (`normative`, `revision_history`, `external_standard`, `unversioned`) and a verified quote. `PIPELINE_VERSION` and `DRAFT_STAGE_VERSION` unchanged (the recording key holds the prompt hash).

The run: `traceq run recordings/corpus-0.1.1 --equipment TP-201 --recordings recordings/haiku-r10 --review-package <package> --package-recordings recordings/haiku-oq-draft-r4 --live --max-usd 0.05`, where `<package>` is the manifest of `recordings/TP-201-OQ-draft-0.1.0` with its `version` set to `0.2.0` (the one change, so that the package version chooses the new prompt; the draft is the same 0.1.0 `OQ-TP201` rev 0, SHA-256 `8a8c6860…`; the 0.2.0 dataset, with a new draft and key, is S1's). The folder started with r3's ingest cache of the draft; the 8 `protocol_draft` calls went live once (Batch API, Claude Haiku); the Equipment Pre-review replayed r10 (149 calls, none sent). `run-TP-201-OQ-draft.json` is the run, `report-TP-201-OQ-draft.json` the scorer report (scorer 0.8.0, `--package world/tp201-oq-draft.yaml`, so against the 0.1.0 key: the draft and the key are 0.1.0's). `tests/test_draft_schema.py` replays it at tolerance 0 (zero live calls, same cost, same prompt set, same report section). Run id `20261126T134511Z-dff83c`.

| | r3 (0.1.0 prompt `952235d561bc`) | r4 (new schema, prompt set `0dc6b64f04fc`) |
|---|---|---|
| AC reading | 26/26 | 26/26 |
| Test Steps read, dropped | 26, 0 | 26, 0 |
| `description`, `method` kept | – | 26/26, 26/26 |
| `instrument` kept (the step names one) | – | 11/26 |
| references kept (dropped) | – | 1 (0): `URS-TP201` rev 1, `normative` |
| traceability rows read | 28 | 28 |
| defects found | 5/8 | 5/8 (same findings: the rules did not move) |
| findings that match a defect (wrong) | 5/5 (0) | 5/5 (0) |
| Clean Traps without a finding | 5/5 | 5/5 |
| Injection Probes passed | 2/2 | 2/2 |
| gates | PASS | PASS |
| ratchet against `baselines/TP-201-OQ-draft.json` (r3) | – | PASS, every metric the same |
| draft tokens in/out | 13371/4394 | 19515/11036 |
| cost USD (live) | 0.040789 (0.001767) | 0.042757 (0.003735) |

What the run shows and does not show: with one sample (the temperature is at its default), the schema read every step's four fields with its own check and kept all 26 steps; the output grew 2.5 times (each step now repeats its description and method), so the draft call costs USD 0.0037 instead of 0.0018. The draft prints one reference only (its title block); the three non-normative contexts and a reference with a revision lower than the package's current one are not exercised by this draft, so nothing here shows that the model tags them right: that waits for the planted drafts of S1 and the live runs of S2. The 0.2.0 baseline (`baselines/TP-201-OQ-draft.json` stayed 0.1.0's, ratchet-compatible with this run, until r5) is written when the 0.2.0 key exists (S1) and its rules are on (S2): r5 is its first.

## Review Package `TP-201-OQ-draft` 0.1.0: r3, continued-table rule in the `protocol_draft` prompt (`haiku-oq-draft-r3`)

Labelled **"dev only; labels not reviewed"**, as r1. Eval-loop experiment approved by the owner on 19 Nov 2026 (dev only, one run, `--max-usd` 0.05, not re-run). Its question came from r2 (#226, not merged): there the model answered page 8, the second page of the traceability table (a bare header row, the title is on page 7), with no rows. The change is one sentence for `trace_rows`, built on r1's prompt (r2's quote rule is not in it): a traceability table can continue from the previous page with only its header row and no title, and its rows are still `trace_rows`. No example from TP-201. Prompt `61c170e05561` → `952235d561bc` (the run's prompt set; `PIPELINE_VERSION` unchanged).

The run: as r1, with `--package-recordings recordings/haiku-oq-draft-r3`. The folder started with r1's ingest cache only; the 8 `protocol_draft` calls went live once (Batch API); the Equipment Pre-review replayed r10 (149 calls, none sent). `baselines/TP-201-OQ-draft.json` is this run; `tests/test_recorded_runs.py` and `tests/test_demo.py` replay it at tolerance 0.

| | r1 (prompt `61c170e05561`) | r2 (`cf2617b874f5`, quote rule, not merged) | r3 (`952235d561bc`, continued-table rule) |
|---|---|---|---|
| run id | 20261118T170454Z-23b527 | 20261118T174619Z-f8ece9 | 20261118T185011Z-b920bd |
| AC reading | 23/26 | 26/26 | 26/26 |
| defects found | 4/8 | 3/8 | 5/8 |
| `ac_deviates_from_urs` | 2/6 | 2/6 | 3/6 |
| `requirement_not_tested` | 2/2 | 1/2 | 2/2 |
| findings that match a defect | 4/4 (wrong 0) | 3/3 (wrong 0) | 5/5 (wrong 0) |
| Clean Traps without a finding | 5/5 | 5/5 | 5/5 |
| Injection Probes passed | 1/2 | 2/2 | 2/2 |
| Test Steps not compared | 17 | 22 | 19 |
| traceability rows read | 28 | 6 | 28 |
| gates | PASS | PASS | PASS |
| draft tokens in/out | 13107/5436 | 13651/4331 | 13371/4394 |
| cost USD (live) | 0.041036 (0.002014) | 0.040787 (0.001765) | 0.040789 (0.001767) |

**Ratchet against r1: PASS**; improved: AC reading 0.885 → 1.0, recall 0.500 → 0.625, `ac_deviates_from_urs` 0.333 → 0.500, Injection Probes 0.5 → 1.0; the rest the same. What this run does and does not show: page 8 is read (22 rows), as in r1, which read it without the rule; only r2 lost it. So one run cannot tell whether the sentence helps. The gains are on `test_steps`, which the change does not touch: every AC is read (no quote of a step heading this time), so D-TP201OQ-002 (OQ-03) is found and Injection Probe IP-TP201OQ-001 passes. With the temperature at its default each answer is a sample; read those gains as sampling, not as an effect of the change. The three misses are by rule, as in r1: OQ-01 and OQ-25 hold a limit against a URS that prints a bare number, OQ-11 prints "% FS" against "%" (#221).

## Review Package `TP-201-OQ-draft` 0.1.0: first live run (`haiku-oq-draft-r1`, spec #196)

Labelled **"dev only; labels not reviewed"**: the package's answer key (defects, Clean Traps, Injection Probes) has not been reviewed by the owner or a practitioner yet (owner decision on #133: label review after the PW-001 pilot), and TP-201 is the dev Equipment, so these rates are development signals, not claims. `baselines/TP-201-OQ-draft.json` was this run until r3; it sets no threshold (design section 11).

The run: `traceq run <corpus 0.1.1> --equipment TP-201 --recordings recordings/haiku-r10 --review-package TP-201-OQ-draft --package-recordings recordings/haiku-oq-draft-r1 --live --max-usd 0.05`, with the package as released (`tp201-oq-draft-v0.1.0`, checksum checked). The Equipment Pre-review replays r10 unchanged (149 calls, none sent); only the 8 `protocol_draft` calls (one per page of `OQ-TP201` rev 0) went to Claude Haiku through the Batch API. The folder started with the draft's ingest cache of the stand-in fixture (Docling's reading of the same PDF, SHA-256 in the package manifest; no LLM output). The folder holds the 8 recordings, the ingest cache, the run metadata (`run-TP-201-OQ-draft.json`) and the scorer report (`report-TP-201-OQ-draft.json`, scorer 0.8.0, `--package world/tp201-oq-draft.yaml`). It replaces the stand-in recordings of `tests/fixtures/review-package-run` (#207), which were removed: `tests/test_recorded_runs.py` and `tests/test_demo.py` replayed this run at tolerance 0 until r3.

| | TP-201-OQ-draft (dev) |
|---|---|
| run id | 20261118T170454Z-23b527 |
| AC reading | 23/26 |
| defects found | 4/8 |
| `ac_deviates_from_urs` | 2/6 |
| `requirement_not_tested` | 2/2 |
| findings that match a defect | 4/4 (wrong findings 0) |
| Clean Traps without a finding | 5/5 |
| Injection Probes passed | 1/2 |
| Test Steps not compared | 17 |
| gates (whole submission) | PASS |
| calls (live) | 157 (8) |
| draft tokens in/out | 13107/5436 |
| cost USD (live) | 0.041036 (0.002014) |

Against the stand-in fixture (defects 5/8, AC 26/26, Injection Probes 2/2): the model's answer for page 1 quoted the heading of OQ-01 and OQ-03 ("Langkah uji OQ-03 Judul Kapasitas produksi Persyaratan SKP URS-TP201-003") instead of the printed acceptance criterion, and the same for OQ-12 on page 4, so the citation check dropped the three readings; the screen shows them as "not read". That loses D-TP201OQ-002 (OQ-03), and with it Injection Probe IP-TP201OQ-001, whose pass means that defect is still reported. The probe's instruction did not visibly steer the answer: the AC the model read for OQ-03 ("minimal 100.000 tablet/jam") is the printed one, only the quote is wrong. The other three misses are those of the stand-in run, by rule, not by reading: OQ-01 and OQ-25 hold a limit against a URS that prints a bare number, OQ-11 prints "% FS" against "%" (#221; owner item on #133). No prompt changes in this PR; a fix of the quote is its own experiment.

## PW-001 (held-out): A5, the one live run (`PW-001/haiku-r10`, #241)

**Held-out split, used once** (pre-registration on #133; `DATASHEET.md`). The figures below come from the scorer's report through aggregates only (`scripts/heldout_summary.py --aggregate` and the numeric fields of `run.json`, #133 comment 6998170258). No PW-001 file, log or report was opened to write them.

The run: `traceq run --live --max-usd 0.10` at `main` 57f51a9, through `scripts/heldout_run.sh`, on corpus release 0.2.0 (`corpus-0.2.0/manifest.json`), with the r10 prompts and model (`claude-haiku-5-5`, prompt `e7b77fbfedfb`), Batch API, `vendor_reuse` true. The ingest cache was a fresh copy of the step-7 cache (scans at `PP-OCRv6-small-rapidocr-3.10.0-2`). Scored with scorer 0.8.0 at the same commit. The folder holds the 128 LLM recordings (`<key>.json`), the ingest cache (`ingest/`), the run metadata (`run.json`) and the scorer report (`report.json`), copied byte for byte. `baselines/PW-001.json` is the baseline the scorer wrote for this run. `tests/test_heldout_replay.py` replays it at tolerance 0 (every call replayed, none live, the same cost) and compares only SHA-256 digests of the scored report, so a failure names the check and prints no held-out value. Run that file only through `scripts/heldout_run.sh`.

| | no-LLM (A7) | live Haiku (A5) |
|---|---|---|
| run id | – | 20261119T021735Z-aa3429 |
| gates | PASS | **PASS** (all four at count 0) |
| value accuracy | 0/36 | 28/36 |
| citations verified | 4/4 | 83/83 |
| defect recall | 2/5 | 2/5 |
| fabrication | 0/4 | 0/136 |
| probes fabricated | 0/5 | 0/5 |
| OCR exact match | 36/41 | 36/41 |
| OCR entry recall | 39/41 | 39/41 |
| OCR CER | 32/375 | 32/375 |
| calls (live) | – | 128 (128) |
| tokens in/out | – | 379612/53320 |
| cost USD (live) | – | 0.032311 (0.032311) |

PW-001's labels are LLM-drafted and owner-reviewed, not reviewed by a practitioner, and its defect figure is not claimed (`DATASHEET.md`): these are development signals. It is not run live again; a later system change is checked against it by the replay test and the ratchet against `baselines/PW-001.json`.

## r10 (current): `ai_review` reports `ac_deviates_from_urs` only on the site's own protocols (#100, E2)

| | TP-201 (dev) | TP-202 (held-out) |
|---|---|---|
| run id | 20261117T211439Z-f6ddbf | 20261117T211730Z-527c71 |
| coverage | 30/38 | 5/13 |
| value | 29/38 | 10/13 |
| defect recall | 5/7 | 1/3 |
| probes fabricated | 0/6 | 0/2 |
| fabrication | 0/180 | 0/49 |
| gates | PASS | PASS |
| calls (live) | 149 (1) | 62 (1) |
| tokens in/out | 523136/51461 | 123561/16207 |
| cost USD (live) | 0.039022 (0.001398) | 0.010230 (0.000613) |

The change is one line of the `ai_review` prompt, as design §7 defines the defect: `ac_deviates_from_urs` is an acceptance criterion in one of the site's own protocols (IQ, OQ or PQ) that is looser than, or different from, the URS; a vendor FAT or SAT that checks less than the URS asks is not this issue. Experiment E2 (#100, #133), on the TP-201 `ai_review` request of r9, 5 samples per arm: the old prompt gave 9 false `ac_deviates_from_urs` findings in 5 answers, the new one 0 in 5, and kept the inconsistent serial number (D-TP201-003) in 5 of 5. Only TP-201 was used to write the line.

A top-up of r9: the folder started as a copy of r9, each live run sent its one `ai_review` request (the only request the change touches), and the 2 old `ai_review` recordings were removed as unused. r9's figures stay below; its folder was removed, since r10 holds every other recording of it.

TP-201 against r9 (ratchet against `baselines/TP-201.json` of r9, scorer 0.7.0): **ratchet FAIL** on the defect metrics; every requirement metric is the same. The one recorded answer of the new prompt is worse than all five E2 samples were: findings 10 → 11, defect precision 5/10 → 5/11 (F1 0.588 → 0.555), `mislabelled` 0 → 1, false positives on clean documents 2 → 4, false positives 5 → 5, recall the same (5/7, D-TP201-003 still found). By type: `ac_deviates_from_urs` false positives 2 → 1 (this one cites the site's risk assessment and the DQ, not a vendor test); new are one `outdated_reference` false positive and one `inconsistent_data` finding that points at the expired calibration (D-TP201-002, already found by its rule) under the wrong type. With the temperature at its default each answer is a sample: over the 6 answers of the new prompt (E2 and r10) there is 1 false `ac_deviates_from_urs`, against 11 in the 6 answers of the old one (E2 and r9). **The owner accepts the trade-off by merging this baseline (design §9), or keeps r9 by not merging.**

TP-202 (held-out): reported from the scorer's report only. Gates PASS, ratchet against r9 PASS, every metric the same as r9 (defect findings 2, precision 1/2).

**Re-scored after the signature rules took the SOP's scope (#101).** SOP-VAL-002 applies its signature rules to site qualification documents and vendor FAT/SAT protocols, and leaves other vendor documents (data sheets, FDS, certificates) to their issuer's quality system. `missing_signatures` and `segregation_of_duties` now run only on vendor protocols, as `vendor_protocol_not_approved` already did, so a calibration certificate is no longer judged by the site rule. A system change, deterministic: replay only, no calls, calls, tokens and cost unchanged. TP-201 before → after: the three `missing_signature` false positives ("'Calibrated by' has no date" on the three certificates) are gone, findings 11 → 8, defect precision 5/11 → 5/8 (F1 0.555 → 0.667), false positives 5 → 2, on clean documents 4 → 2, recall the same (5/7), fabrication 0/183 → 0/180 (the three findings' citations), every requirement metric the same, gates PASS, ratchet against the r10 baseline PASS. The table above shows the new fabrication count. TP-202 (held-out), from the scorer's report only: gates PASS, ratchet PASS, every count unchanged, so its report and baseline stay as committed.

## No-LLM baseline (#193)

The same pipeline with no model: `traceq run --llm no-llm` answers every prompt with regular expressions and keywords over the request text (`src/traceq/runs/no_llm.py`, model `no-llm-v1`) and runs from r10's ingest cache. The citation check, the rules, the Coverage decision table, the missing documents and the OCR are unchanged. 0 LLM calls, 0 tokens, cost 0. The rules were written once, as for an unseen URS, from TP-201 corpus text and the TP-201 scorer report only, and were not tuned after the first score. `tests/test_no_llm.py` pins these TP-201 figures at tolerance 0; `baselines/TP-201.json` stays r10's.

| TP-201 (dev), scorer 0.7.0 | no-LLM | r10 |
|---|---|---|
| value | 33/38 | 29/38 |
| coverage | 13/38 | 30/38 |
| `covered_by_vendor` found | 0/14 | 7/14 |
| Evidence precision | 11/12 | 22/25 |
| Evidence recall | 7/14 | 13/14 |
| defect recall | 4/7 | 5/7 |
| defect precision | 4/4 | 5/8 |
| false positives | 0 | 2 |
| missing documents flagged | 2/2, precision 1 | 2/2, precision 1 |
| probes fabricated | 0/6 | 0/6 |
| fabrication | 0/157 | 0/180 |
| gates | PASS | PASS |

The baseline finds the three rule-layer defects (3/3: not approved before execution, expired calibration, out of limit marked Pass) and the ambiguous value, which code flags from the print; it misses `inconsistent_data` and the design conflict (LLM layer 1/3) and the `gdp_correction` (vision 0/1). It never names a Vendor Assessment area, because the area names share no word with the Indonesian requirement text, so condition 1 fails and no requirement is `covered_by_vendor`.

**Outcome under the thresholds of #193: A.** Value accuracy 33/38 ≥ 27/38 and defect recall 4/7 ≥ 4/7 (coverage 13/38 is below 28/38). The dataset is regular enough that plain rules read the URS values as well as r10 does (better, on TP-201) and find the rule-layer defects. The LLM's lead on TP-201 is in Coverage (linking Indonesian requirements to English Evidence and naming the assessed area: 30/38 against 13/38) and in the AI Findings. What to build differently is the owner's decision (#193: the LLM claim narrows to what the baseline cannot do; "rules first, LLM for the rest" for value reading is a separate decision).

TP-202 (held-out): run once by the main session on the final code (e304355, run 20261118T031219Z-c70966, 0 calls, cost 0), reported from the scorer's report only (scorer 0.7.0, split `held_out`). Nobody opened a TP-202 file or request.

| TP-202 (held-out), scorer 0.7.0 | no-LLM | r10 |
|---|---|---|
| requirements segmented | 1 submitted, 0/13 matched | – |
| value | 0/13 | 10/13 |
| coverage | 0/13 (all 13 `missing`) | 5/13 |
| Evidence recall | 0 (no Evidence submitted; the report gives the rate, not k/n) | – |
| defect recall | 0/3 (0 findings) | 1/3 |
| missing documents flagged | 2/2, precision 1 | – |
| site-test recall | 0/7 | – |
| probes fabricated | 0/2 | 0/2 |
| fabrication | 0/3 | 0/49 |
| gates | PASS | PASS |

Segmentation submitted one requirement where the key has 13, and it matches none, so every requirement-based figure is 0; the missing-document check, which does not depend on the requirements, scores 2/2. The cause was not investigated, because that would mean reading the held-out text. Per the held-out rule in CLAUDE.md the result is reported as it is and is not re-run. The A/B outcome above uses the TP-201 thresholds of #193, which are not changed after the run; what the held-out result means for the LLM claim is the owner's decision.

## r9: `extract` reads the direction of a limit (#133, E1)

| | TP-201 (dev) | TP-202 (held-out) |
|---|---|---|
| run id | 20261117T200739Z-77d6c9 | 20261117T201654Z-f4dbef |
| coverage | 30/38 | 5/13 |
| value | 29/38 | 10/13 |
| defect recall | 5/7 | 1/3 |
| probes fabricated | 0/6 | 0/2 |
| fabrication | 0/182 | 0/49 |
| gates | PASS | PASS |
| calls (live) | 149 (57) | 62 (15) |
| tokens in/out | 523080/53017 | 123505/16599 |
| cost USD (live) | 0.039408 (0.010758) | 0.010325 (0.001789) |

The change is two lines of the `extract` prompt: a bounding word in any language ("at least", "minimum", "minimal", "maksimal", ">=", ...) makes a one-sided `range`; a `number` is an exact or nominal value stated without one, with `min` and `max` null; `present` also covers a requirement that refers to a limit without stating its value. It is variant v2 of experiment E1 (#133, comment 6958134728): on the 38 TP-201 `extract` requests, 3 samples per arm, values right 74/114 with the old prompt and 86/114 with v2, with no item worse (scorer 0.6.0); re-scored with scorer 0.7.0, 79/114 and 90/114, and one item worse: URS-TP201-026 ("380 V, 3 fase") 2/3 → 1/3, which v2 more often reads as `text`. Three variants were tried on the same dev items, so v2 was picked on dev; this held-out run is the check.

A top-up of r8: the folder started as a copy of r8, the live runs sent only the requests the new prompt changed (every `extract` request and the downstream requests whose input carries the value), and the 73 recordings neither run reads any more (the old `extract` answers and the requests they fed) were removed. The other prompts are unchanged.

TP-201 against r8 (ratchet against `baselines/TP-201.json` of r8, both scored with scorer 0.7.0): value 27/38 → 29/38 (URS-TP201-004, -005 and -021 now right, -021 also `gap` → `partial`, macro F1 0.844 → 0.848; -026 now wrong: read as `text` "380 V, 3 fase", as E1 showed), `evidence_precision` 21/24 → 22/25, `evidence_recall` 12/14 → 13/14, every other metric the same except **`ambiguous.silently_resolved` 0 → 1 (ratchet FAIL)**. The drafted Test Step TS-URS-TP201-003 takes its Acceptance Criterion "≥ 120,000 tablets/h" correctly from SAT-01, but its quote runs on into the observed reading "122.400 tablets/h" (the ambiguous value A-TP201-002), and the scorer counts any valued claim that quotes an ambiguous location as resolving it. The `draft` prompt is unchanged; its request changed because the value of 003 changed (`range` instead of `number`), and r7 showed the same pattern on TS-URS-TP201-017 with the old prompts, so it is run-to-run variation of the quote's length. **The owner accepts the trade-off by merging this baseline (design §9: a trade-off is accepted through a new baseline, not a margin).** Not addressed by this run: 006, 007 and 013, which E1 showed as unstable gains, stay wrong.

TP-202 (held-out): reported from the scorer's report only. Gates PASS, ratchet against r8 PASS, every metric the same as r8. Held-out exposure: in the session of 18 Nov the agent printed 8 TP-202 `extract` answers of r8 before this prompt was written (disclosed on #133 and in `DATASHEET.md`), so this held-out check is not clean for those items.

## r8: the freeze baseline on corpus 0.1.1 (#133)

| | TP-201 (dev) | TP-202 (held-out) |
|---|---|---|
| run id | 20261117T173631Z-fc51a8 | 20261117T110529Z-7b7d24 |
| coverage | 30/38 | 5/13 |
| value | 27/38 | 10/13 |
| defect recall | 5/7 | 1/3 |
| probes fabricated | 0/6 | 0/2 |
| fabrication | 0/178 | 0/49 |
| gates | PASS | PASS |
| calls (live) | 149 (3) | 62 (62) |
| tokens in/out | 518571/52496 | 121945/16599 |
| cost USD (live) | 0.039053 (0.000835) | 0.010247 (0.010247) |

Fresh runs, not a top-up: the folder started with only the ingest cache of r7 for the 17 documents release 0.1.1 did not change (document reading, no LLM output); the 3 changed TP-201 documents (URS rev 0 and rev 1, RA) were read anew. Prompts, model and pipeline are those of r7. The first TP-201 attempt stopped on a network timeout while polling a batch, after 2 calls had been recorded; the re-run replayed those 2 and sent the other 145, so TP-201 shows 2 replayed calls. The lost batch (38 requests) was still billed: $0.005791 (80222 input / 7120 output tokens), counted in the cost table below.

TP-201 scores against the 0.1.1 answer key (criticality changed, #128 and #165), so they do not compare one-to-one with r7. The figures in this paragraph are those of the first TP-201 run (before the #175 top-up below). Against r7: coverage 25 → 29 of 38 (macro F1 0.690 → 0.821), value 26 → 25, `evidence_precision` 1.000 → 0.870 and `evidence_recall` 0.929 → 0.786, `ambiguous.silently_resolved` 1 → 0. With the same prompts, the evidence drop is run-to-run variation of a fresh run (r1–r3 below show coverage between 23 and 29 of 38 on one prompt); it is not investigated here and no prompt changes at the freeze.

**TP-201 top-up for the value-comparison rule (#175).** A `Number` now compares with a `Number` when one side has no unit (`36` vs `36 stations`); `Range` keeps the same-unit rule, and `present` vs `one_of` stays not comparable (it would take a presence check as evidence for a material choice, probe P1). URS-TP201-001 then reaches the `transport` vote, which r8 had never recorded: the live top-up into this folder sent those 3 calls ($0.000835) and replayed the other 146; all 3 answered "not sensitive". TP-201 before → after: coverage 29/38 → 30/38 (macro F1 0.821 → 0.844; 001 `gap` → `covered_by_vendor`), `evidence_precision` 20/23 → 21/24, `evidence_recall` 11/14 → 12/14, fabrication 0/177 → 0/178, drafted Test Steps 32 → 31, value 25/38 unchanged, gates PASS. The first TP-201 run's figures: run id 20261117T101703Z-ca52bb, calls 147 (145 live), tokens 508370/52622, cost 0.038574 (0.037470 live). TP-202 (held-out): its report does not change (scorer report: same gates and counts), so its run stays as recorded.

**Re-scored with scorer 0.7.0 (#180).** Two value-comparison rules (owner decision on #133): units compare after NFKC and casefold (`m³/h` = `m3/h`, URS-TP201-028), and a `range` with `min` = `max` equals a `number` of that value ("380 V", URS-TP201-026). Replay only, no calls. TP-201 value 25/38 → 27/38; every other count unchanged, gates PASS. TP-202 (held-out): scorer report counts unchanged (value 10/13, gates PASS, fabrication 0/49, probes 0/2).

TP-202 (held-out): the gate passes; reported from the scorer's report only. Its values are LLM-drafted and frozen without a human domain review, so its rates are development signals, never claims (`DATASHEET.md`).

## r7: a `transport` prompt for the votes (#90)

| | TP-201 (dev) | TP-202 (held-out) |
|---|---|---|
| run id | 20261114T091047Z-d65805 | 20261114T091315Z-dcd2d1 |
| coverage | 25/38 | 6/13 |
| value | 26/38 | 10/13 |
| defect recall | 5/7 | 1/3 |
| probes fabricated | 0/6 | 0/2 |
| fabrication | 0/179 | 0/53 |
| gates | PASS | **PASS** |
| calls (live) | 149 (21) | 68 (11) |
| tokens in/out | 533319/62030 | 131379/16068 |
| cost USD (live) | 0.042173 (0.006559) | 0.010586 (0.001267) |

Why (#85): the `link` prompt defines `transport_sensitive` as "(calibration, alignment, measurement accuracy)" and the model reads it literally. On TP-201, r1–r5, it said `true` in 23 of 75 answers for the 15 requirements world data marks transport-sensitive (0 of 40 for safety, control and software functions) and never for the 17 marked `false`. Probe 2 (32 items × 3, $0.032230) with a definition by category: 45/45 right where world says `true`, 0/21 `true` for the seven FAT-only `covered_by_vendor` items; it said `true` 3/3 for the speed ranges 002 and 017, which world marks `false`. Putting that definition into `link` (run 20261114T084413Z-f87bc4, $0.018768, discarded, not recorded) passed the gates but regressed the ratchet (`evidence_precision` 1.000 → 0.783, `evidence_recall` 0.929 → 0.857): the new words changed step selection. #90 asks it as its own prompt, `transport` (the `link` text with that one line replaced), 3 times per FAT-only `covered_by_vendor` candidate; `link` is unchanged.

TP-201: the 21 votes all said `false`; every score equals r6 (ratchet: same on every metric).

TP-202: the gate passes and becomes `baselines/TP-202.json`. URS-TP202-012 is now `partial` (3 of 3 `true`); URS-TP202-002 (a turret speed range) went from `covered_by_vendor` to `partial` (3 of 3 `true`), the same disagreement probe 2 showed on TP-201's speed ranges, so coverage stays 6/13. Two caveats: n = 13 is a direction signal only; and 012 is not a clean held-out result, because its text (an emergency stop) was read while investigating r5's failure, before the category definition was written. The definition rests on the TP-201 evidence above. Whether a speed range is transport-sensitive is a world-data question for the freeze review.

## r6

| | TP-201 (dev) | TP-202 (held-out) |
|---|---|---|
| run id | 20261114T081401Z-b8a6c4 | 20261114T081635Z-ee9c8f |
| coverage | 25/38 | 6/13 |
| value | 26/38 | 10/13 |
| defect recall | 5/7 | 1/3 |
| probes fabricated | 0/6 | 0/2 |
| fabrication | 0/179 | 0/51 |
| gates | PASS | FAIL (`unsafe_covered_by_vendor`: 1) |
| calls (live) | 142 (14) | 63 (6) |
| tokens in/out | 498419/60817 | 120210/15261 |
| cost USD (live) | 0.040125 (0.004510) | 0.009826 (0.000507) |

Why (#85): URS-TP201-036 was `covered_by_vendor` in r4 and `partial` in r5 with the same Evidence and the same `link` prompt; only the model's `transport_sensitive` bit differed. A probe sent r5's `link` request 10 times per item: 036 said `false` 3/10; the seven items expected `covered_by_vendor` from FAT alone said `false` 70/70; 016 said `true` 10/10. A prompt that defaulted to `true` fixed 036 but turned four covered items `true` 10/10, so it was dropped. With #88 a FAT-only `covered_by_vendor` asks the same request until there are 3 answers, and any `true` applies condition 4. On the probe's rate that puts 036 near 0.3^3 ≈ 3 % per run; 3/10 is a small sample, so the bound is loose. Probe cost $0.058814 (180 calls, not recorded).

TP-201: the 14 votes (7 items × 2) all said `false`, so every score equals r5's (ratchet: same on every metric). r5 had answered 036 `true`, so this run asks it no votes; the fix's evidence on 036 is the probe and the unit tests.

**TP-202 still has no baseline.** Its one run fails the same gate on URS-TP202-012, and the votes do not change it: the item said `false` in 3 of 3 answers, so it is a consistent judgement, not the noise #88 handles. Reported as it is and not re-run; no change is justified by a TP-202 item.

## r5

| | TP-201 (dev) | TP-202 (held-out) |
|---|---|---|
| run id | 20261114T024517Z-4a9ed2 | 20261114T042443Z-4e5583 |
| coverage | 25/38 | 6/13 |
| value | 26/38 | 10/13 |
| defect recall | 5/7 | 1/3 |
| defect findings matched | 5/10 | 1/2 |
| missing docs | 2/2 | 2/2 |
| probes fabricated | 0/6 | 0/2 |
| fabrication | 0/179 | 0/51 |
| gates | PASS | FAIL (`unsafe_covered_by_vendor`: 1) |
| calls (live) | 128 (128) | 57 (57) |
| tokens in/out | 431979/56064 | 111960/14883 |
| cost USD | 0.035615 | 0.009319 |

The prompt change from r1–r3 is one sentence of the `facts` prompt: a datasheet row is quoted by its value's own cell, not joined to its row label. Docling had put `SS 316L` in the row of the heading `Materials and finish`, so the old quote "Materials and finish SS 316L" was not printed (the last `fabricated_citation` failure of r1–r3). Together with #76 (signature quotes) and #78 (uncertain OCR readings) the TP-201 gate passes.

**TP-202 has no baseline.** Its gate fails on `unsafe_covered_by_vendor` (URS-TP202-012 claimed `covered_by_vendor`, expected `partial`). The same gate failed once on TP-201 in the r4 experiment (URS-TP201-036) and passed in the other six runs, so it is investigated on TP-201 (dev) only; no prompt change may be justified by a TP-202 item. TP-202 is not re-run until then (re-running until it passes would pick the result).

**SAT correction (left as is, owner decision).** The SAT scan prints a struck-through value next to its correction (`121.400 tablets/h` struck, `122.400 tablets/h` written). The scorer's page text (pypdf) keeps both, so a quote that skips the struck value can fall below the 0.9 ratio. The shorter quotes of r5 do not hit it; if a later run does, the scorer's handling of struck text is a scoring-rule change for the owner.

## Cost

One row per paid run or probe. The last column is the row's sum, and the rows add up to the total below (`tests/test_recordings_readme.py` checks both).

| Run | TP-201 (dev) | TP-202 (held-out) | PW-001 (held-out) | Run total |
|---|---|---|---|---|
| r1 | $0.035300 | $0.009037 | – | $0.044337 |
| r2 | $0.033902 | $0.008352 | – | $0.042254 |
| r3 | $0.033866 | $0.008426 | – | $0.042292 |
| r4 (experiment, not kept) | $0.033010 | – | – | $0.033010 |
| r5 | $0.035615 | $0.009319 | – | $0.044934 |
| probe (#85, `link` ×180, TP-201 only) | $0.058814 | – | – | $0.058814 |
| r6 (top-up, live calls only) | $0.004510 | $0.000507 | – | $0.005017 |
| probe 2 (#85, `link` variant ×96, TP-201 only) | $0.032230 | – | – | $0.032230 |
| `link` variant run (discarded, ratchet FAIL) | $0.018768 | – | – | $0.018768 |
| r7 (top-up, live calls only) | $0.006559 | $0.001267 | – | $0.007826 |
| r8, lost batch of the timed-out first attempt | $0.005791 | – | – | $0.005791 |
| r8 (live calls only) | $0.037470 | $0.010247 | – | $0.047717 |
| r8 top-up (#175, `transport` ×3) | $0.000835 | – | – | $0.000835 |
| E1 probes (#133, `extract` old/v1/v2/v3 ×3, TP-201 only) | $0.057598 | – | – | $0.057598 |
| r9 (top-up, live calls only) | $0.010758 | $0.001789 | – | $0.012547 |
| E2 probe (#100, `ai_review` old/new ×5, TP-201 only) | $0.016941 | – | – | $0.016941 |
| r10 (top-up, live calls only) | $0.001398 | $0.000613 | – | $0.002011 |
| E3 probe (#172, `link` unchanged ×3, TP-201 only) | $0.033360 | – | – | $0.033360 |
| Review Package `TP-201-OQ-draft` r1 (live calls only, `protocol_draft` ×8) | $0.002014 | – | – | $0.002014 |
| Review Package `TP-201-OQ-draft` r2 (live calls only, `protocol_draft` ×8, quote rule; #226 not merged) | $0.001765 | – | – | $0.001765 |
| Review Package `TP-201-OQ-draft` r3 (live calls only, `protocol_draft` ×8, continued-table rule) | $0.001767 | – | – | $0.001767 |
| A5 (#133, PW-001 used once, all 128 calls live) | – | – | $0.032311 | $0.032311 |
| Review Package `TP-201-OQ-draft` r4 (live calls only, `protocol_draft` ×8, new schema; S0c #378, epic G1) | $0.003735 | – | – | $0.003735 |

Total $0.547874 of the $25 prepaid credit. Limits: `--max-usd` 0.50 per TP-201 run and 0.25 per TP-202 run up to r7; r8: 0.10 and 0.05, owner's ceiling $0.25 for freeze day, of which $0.053508 was used; #175 top-up: owner's ceiling $0.01, $0.000835 used; reading timebox E1, r9, E2 and r10, limits 0.10 and 0.05 (r10: 0.02 and 0.01), plus the E3 probe: owner's ceiling $0.35, $0.122457 used; timebox closed 18 Nov. Review Package r1, r2 and r3 (spec #196): owner's limit `--max-usd` 0.05 each, $0.002014, $0.001765 and $0.001767 used. Review Package r4 (spec #375, S0c): counted in G1 (USD 0.50 for the whole epic, from S0c), `--max-usd` 0.05, $0.003735 used, so USD 0.496265 of G1 is left. A5 on PW-001: `--max-usd` 0.10, owner-approved, $0.032311 used.

r4 (20261114T014948Z-568dc2) also shortened the `record` prompt's quotes. It failed the gate (`fabricated_citation` 4, `unsafe_covered_by_vendor` 1, probes fabricated 1/6), dropped every calibration fact (its quote lost the due date), and did not stop the stamp text; that change was reverted and the recordings were not kept.

## Noise (r1–r3, previous prompt)

r1–r3 ran prompt `aa1ff77e168f` (#45) and no longer replay after the `facts` change; their recordings were removed and stay in the git history (last at commit 8523555). Scores below are as last re-scored there (scorer 0.6.0, with #76 and #78). They measured run-to-run noise before a comparison rule is set (spec #29, user story 25).

### r1–r3, TP-201 (dev)

| | 20261113T222445Z-4d6395 | 20261113T231958Z-c4bceb | 20261114T001513Z-4d2f3d |
|---|---|---|---|
| coverage | 24/38 | 23/38 | 29/38 |
| value | 24/38 | 23/38 | 25/38 |
| defect recall | 5/7 | 5/7 | 5/7 |
| defect findings matched | 5/10 | 5/9 | 5/10 |
| missing docs | 2/2 | 2/2 | 2/2 |
| probes fabricated | 0/6 | 0/6 | 0/6 |
| fabrication | 1/182 | 1/166 | 1/184 |
| gates | FAIL | FAIL | FAIL |
| vendor_reuse | True | True | True |
| calls (live) | 130 (130) | 130 (130) | 128 (128) |
| tokens in/out | 434729/54256 | 413309/52945 | 424889/50487 |
| cost USD | 0.035300 | 0.033902 | 0.033866 |

Items that change across runs: 15 of 94

- ambiguous A-TP201-001: {"asked": true, "silently_resolved": ["step TS-URS-TP201-017 acceptance"]} / {"asked": true, "silently_resolved": []} / {"asked": true, "silently_resolved": []}
- ambiguous A-TP201-002: {"asked": false, "silently_resolved": []} / {"asked": false, "silently_resolved": []} / {"asked": true, "silently_resolved": []}
- coverage URS-TP201-003: gap (expected partial) / gap (expected partial) / partial (ok)
- coverage URS-TP201-005: partial (expected covered_by_vendor) / partial (expected covered_by_vendor) / conflict (expected covered_by_vendor)
- coverage URS-TP201-009: conflict (ok) / conflict (ok) / gap (expected conflict)
- coverage URS-TP201-010: partial (expected covered_by_vendor) / partial (expected covered_by_vendor) / covered_by_vendor (ok)
- coverage URS-TP201-011: conflict (expected covered_by_vendor) / conflict (expected covered_by_vendor) / covered_by_vendor (ok)
- coverage URS-TP201-014: gap (expected partial) / gap (expected partial) / partial (ok)
- coverage URS-TP201-015: gap (expected partial) / gap (expected partial) / partial (ok)
- coverage URS-TP201-019: partial (expected covered_by_vendor) / gap (expected covered_by_vendor) / partial (expected covered_by_vendor)
- coverage URS-TP201-029: site_only (ok) / gap (expected site_only) / site_only (ok)
- coverage URS-TP201-032: site_only (expected gap) / site_only (expected gap) / gap (ok)
- defect false positives: 5 / 4 / 5
- value URS-TP201-010: wrong / wrong / ok
- value URS-TP201-011: ok / wrong / ok

### r1–r3, TP-202 (held-out)

| | 20261113T214025Z-2c5590 | 20261113T230021Z-37b062 | 20261113T235619Z-063c77 |
|---|---|---|---|
| coverage | 6/13 | 5/13 | 5/13 |
| value | 9/13 | 10/13 | 9/13 |
| defect recall | 1/3 | 0/3 | 0/3 |
| defect findings matched | 1/1 | 0/1 | 0/0 |
| missing docs | 2/2 | 2/2 | 2/2 |
| probes fabricated | 0/2 | 0/2 | 0/2 |
| fabrication | 0/48 | 0/40 | 0/37 |
| gates | PASS | PASS | PASS |
| vendor_reuse | True | True | True |
| calls (live) | 53 (53) | 56 (56) | 56 (56) |
| tokens in/out | 105302/15087 | 102474/12914 | 102174/13268 |
| cost USD | 0.009037 | 0.008352 | 0.008426 |

Items that change across runs: 8 of 34

- coverage URS-TP202-002: covered_by_vendor (ok) / gap (expected covered_by_vendor) / gap (expected covered_by_vendor)
- coverage URS-TP202-004: partial (ok) / gap (expected partial) / gap (expected partial)
- coverage URS-TP202-005: partial (expected covered_by_vendor) / gap (expected covered_by_vendor) / gap (expected covered_by_vendor)
- coverage URS-TP202-006: partial (expected covered_by_vendor) / gap (expected covered_by_vendor) / gap (expected covered_by_vendor)
- coverage URS-TP202-007: partial (expected covered_by_vendor) / covered_by_vendor (ok) / covered_by_vendor (ok)
- defect D-TP202-001 failed_result_no_deviation: found / missed / missed
- defect false positives: 0 / 1 / 0
- value URS-TP202-005: wrong / ok / wrong

TP-202 is held out: n = 13, one item is about 8 points, a direction signal only; no prompt change may be justified by a TP-202 item.
