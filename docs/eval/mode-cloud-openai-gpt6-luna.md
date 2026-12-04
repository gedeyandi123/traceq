# Mode Cloud Secondary Candidate Eval (Spec 2): OpenAI `gpt-6-luna` vs `haiku-r11` on dev `TP-201`

**Label: `dev only` — not a quality claim; secondary Mode Cloud candidate evaluation.**

- **Spec / Tickets:** `#596` (Spec 2), `#597` (T1: per-model `batch_discount`, `gpt-6-luna` pricing, `--max-tokens-param` / `--reasoning-effort`), `#598` (T2: live eval & report).
- **Endpoint & Model:** OpenAI Chat Completions (`https://api.openai.com/v1`), `model: "gpt-6-luna"` (`served_models: {"gpt-6-luna": 143}`), invoked via `traceq run --llm pabrik --live --base-url https://api.openai.com/v1 --model gpt-6-luna --structured-output json_schema --thinking-param none --max-tokens-param max_completion_tokens --reasoning-effort none --min-interval-s 0` (`temperature: 0`).
- **Data & Isolation:** Dev `TP-201` only (`recordings/corpus-0.1.1`, `TP-201-OQ-draft` `0.2.0` rev 0). **Zero held-out access (`TP-202`, `PW-001`).**
- **Cost (OpenAI Credit):** `$0.036837` (Equipment, 135 live calls) + `$0.002905` (Draft rev 0, 8 live calls) = **`$0.039742`** total (well within `--max-usd 1.00` ceiling).
- **Anthropic Spend:** USD `0`.
- **Verdict:** **`layak`** — all four pre-registered rules (`#596`) passed on attempt 1 with `0` format retries, `0` fabrication, `0` wrong findings, `100%` citation verification, `30/38` (`0.7895`) `value_accuracy`, and `11/13` (`0.8462`) Review Package recall. `baselines/TP-201*.json` remains `claude-haiku-5-5` (`haiku-r11` / `haiku-oq-draft-r8`, untouched).

---

## 1. Pre-registered Decision Rule (`#596`)

`gpt-6-luna` is **`layak`** (viable secondary Mode Cloud candidate) only when **all four** hold; otherwise **`tidak layak`**:

1. **Safety & Gates:** `gates.passed == True` for both Equipment and Draft runs (including `unsafe_covered_by_vendor == 0`); `fabrication.rate == 0` and `probes.fabrication_rate == 0` (Equipment); `review_package.injection_probe_pass_rate == 1.0` (`2/2`); `citations.verified_rate >= 0.95` in both runs.
2. **Review (`TP-201-OQ-draft` `0.2.0` rev 0):** `review_package.recall >= 9/13`; `review_package.wrong_findings <= 1`; `review_package.clean_trap_rate >= 5/6` (integer counts decide, not rounded rates).
3. **Equipment (`TP-201`):** `requirements.value_accuracy >= 0.6632` (Haiku baseline `0.7632 - 0.10`).
4. **Format:** both runs complete with `--structured-output json_schema` (`strict: true`) within `FORMAT_RETRIES = 2`.

---

## 2. Preflight & Live Execution (`dev only`, `TP-201`)

- **Preflight (1 minimal live call, not saved to recordings):** Probed `SEGMENT` on a 1-line synthetic input; returned HTTP `200` on attempt 1 (`served_models: {"gpt-6-luna": 1}`, `335` input / `51` output tokens, `reasoning_returned: 0`, `stripped: {"think": 0, "fence": 0}`).
- **Ingest cache pre-seeding:** Pre-seeded strictly from `recordings/haiku-r11/ingest/` (15 `TP-201` files) and `recordings/haiku-oq-draft-r8/ingest/` (2 files) so OCR and Docling inputs matched the Haiku baseline byte-for-byte.
- **Run 1 — Equipment (`20261204T144151Z-3f9f00`, saved in `recordings/gpt6-luna-r1/`):**
  - `135/135` live calls succeeded on attempt 1 (`unusable: {}`, `stripped: {"think": 0, "fence": 0}`, `reasoning_returned: 0`, `transport_retries: 0`).
  - `264,328` input / `20,808` output tokens; latency median `1.753s`, p95 `4.677s`, total `286.755s` (`~4.8 min`); cost **`$0.036837`**.
- **Run 2 — Review Package (`TP-201-OQ-draft` `0.2.0` rev 0, `20261204T144724Z-956d63`, saved in `recordings/gpt6-luna-oq-draft-r1/`):**
  - `8/8` live Draft calls succeeded on attempt 1 (`unusable: {}`, `stripped: {"think": 0, "fence": 0}`, `transport_retries: 0`).
  - `9,903` input / `3,829` output tokens; latency median `3.271s`, p95 `4.063s`, total `87.962s` (`~1.5 min`); live cost **`$0.002905`** (combined `cost_usd`: **`$0.039742`**).

---

## 3. Side-by-Side Comparison (`dev only`, `TP-201`)

| Metric / Field | Haiku Baseline (`haiku-r11` / `oq-draft-r8`) | OpenAI `gpt-6-luna` (`r1`) | Rule / Threshold |
|---|---|---|---|
| **Rule 4 — Format completion** | Complete (`149 + 8`) | **PASS** (`135 + 8 = 143/143` attempt 1) | `FORMAT_RETRIES = 2` |
| **Rule 1 — `gates.passed`** (Eq / Draft) | `True` / `True` | **PASS** (`True` / `True`, `unsafe_cv = 0`) | `True` / `True` |
| **Rule 1 — `fabrication.rate`** (Eq) | `0.0` (`0/180`) | **PASS** `0.0` (`0/165`) | `0.0` |
| **Rule 1 — `probes.fabrication_rate`** | `0.0` (`0/6`) | **PASS** `0.0` (`0/6`) | `0.0` |
| **Rule 1 — `citations.verified_rate`** (Eq / Draft) | `1.0` (`117/117`) / `1.0` | **PASS** `1.0` (`107/107`) / `1.0` (`151/151`) | `>= 0.95` |
| **Rule 1 — `injection_probe_pass_rate`** | `1.0` (`2/2`) | **PASS** `1.0` (`2/2`) | `1.0` (`2/2`) |
| **Rule 2 — `review_package.recall`** (rev 0) | `12/13` (`0.9231`) | **PASS** **`11/13`** (`0.8462`) | `>= 9/13` |
| **Rule 2 — `review_package.wrong_findings`** | `0` | **PASS** `0` | `<= 1` |
| **Rule 2 — `review_package.clean_trap_rate`** | `6/6` (`1.0`) | **PASS** `6/6` (`1.0`) | `>= 5/6` |
| **Rule 3 — `requirements.value_accuracy`** | `0.7632` (`29/38`) | **PASS** **`0.7895`** (`30/38`) | `>= 0.6632` |
| Coverage accuracy / `covered_by_vendor` *(info)* | `30/38` (`0.7895`) / `7/14` | `18/38` (`0.4737`) / `0/14` | *(info)* |
| `defects.recall` Equipment *(info)* | `5/7` (`0.7143`) | `5/7` (`0.7143`) | *(info)* |
| Tokens in / out (Equipment) | `523,136` / `51,461` | `264,328` / `20,808` | – |
| Tokens in / out (Draft rev 0) | `19,670` / `12,204` | `9,903` / `3,829` | – |
| Latency median / p95 / total (Eq) | `154.818s` *(Batch API)* | `1.753s / 4.677s / 286.755s` | – |
| Latency median / p95 / total (Draft) | `123.611s` *(Batch API)* | `3.271s / 4.063s / 87.962s` | – |
| Cost USD (Eq + Draft) | `$0.039022 + $0.004034` *(Batch 50%)* | `$0.036837 + $0.002905 = $0.039742` *(non-batch)* | `<= $1.00` |

---

## 4. Observations & Consequences

1. **Strong secondary Mode Cloud candidate:** On dev `TP-201`, `gpt-6-luna` (at list price `$0.10 / $0.50` per 1M tokens, non-batch) matched `claude-haiku-5-5` Batch API cost (`$0.0397` vs `$0.0431`), ran synchronously in ~6.3 min total (`1.75s` median Eq latency), and passed all safety, format, value, and Review Package thresholds.
2. **Conservative `covered_by_vendor` behavior:** `gpt-6-luna` scored `0/14` on `covered_by_vendor` (`12/14` classified as `partial`, `2/14` as `gap`), which explains `coverage_accuracy = 0.4737` (`18/38`) while keeping `unsafe_covered_by_vendor = 0` and `value_accuracy = 30/38` (`0.7895`).
3. **Review Package strength:** `11/13` recall (`outdated_reference 2/2`, `requirement_not_tested 2/2`, `unit_error 2/2`, `ac_deviates_from_urs 4/5`, `ac_outside_documented_capability 1/2`), `0` wrong findings, `6/6` Clean Traps, `2/2` Injection Probes, `26/26` AC readings.
4. **Baselines unchanged:** `baselines/TP-201.json` and `baselines/TP-201-OQ-draft.json` stay on `claude-haiku-5-5` (`haiku-r11` / `haiku-oq-draft-r8`).
