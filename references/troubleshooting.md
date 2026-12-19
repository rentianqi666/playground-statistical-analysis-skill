# Troubleshooting and recovery

Use the actual files and rerun from prepare/plan/execute rather than editing numbers. The scripts make failures explicit in `result.json.failures`, question `reason` fields, `analysis_status`, `contract_status`, `verification_status`, and `verification.json`.

## Triage table

| Symptom | Where to look | Action |
|---|---|---|
| `bootstrap.json not found` | work dir | Run `python /skills/weekly-skill/scripts/prepare_case.py --work /app/work`. |
| `no data file was found` / `data could not be loaded` | `bootstrap.error`, candidates, loader error | Inspect `/input` and `case.json`; use `--data`/`--table` or correct the declared path; support is CSV/TSV/txt/.data/Excel/JSON/read-only SQLite. Do not fabricate data. |
| Header policy warning / `header policy is ambiguous` | `bootstrap.data.header_policy_inferred`, `header_evidence`, `data_snapshot.csv` | Inspect the real first rows; set `data.header_policy` to `header` or `no_header` in the plan. A still-ambiguous plan blocks inference rather than guessing. |
| SQLite table selection ambiguous / no table | `bootstrap.data.sqlite_table_selection`, candidate tables | Set `data.table` to the actual data table in the plan. Notes/readme/provenance tables are skipped by default. |
| `missing method; Agent must predeclare the method` | question reason | Write `method` for each executed question. Valid values are in `references/plan-schema.md`; no-method is a block, not an automatic test. |
| `method ... is not a ... method` / `invalid for N groups` | question reason | Match the method family to the question: t/Welch/MW for 2 groups; ANOVA/Welch ANOVA/Kruskal for 3+; paired/correlation/categorical families likewise. |
| `assumption condition(s) ... not met and no declared fallback` | question reason / `assumption_diagnostics` | Choose a method that fits the design/diagnostics, or declare a supported fallback (e.g. student_t variance_not_equal -> welch_t). Do not ignore assumptions. |
| `fallback loops to the same method` / `invalid ...` | question reason, `fallbacks_applied` | Remove or correct the fallback chain; targets must be valid for the question type and group count. Declarations are checked before execution. |
| `fewer than ... observations` / `x/y ... could not be resolved` | question reason | Check column names/aliases, missing values, grouped counts, and whether numeric coercion dropped values. Use `bootstrap.columns` / `aliases`. |
| `v5 currently supports alpha=0.05 and 95% CIs only` | question reason | Run with the supported common level or report the different requirement as a blocked/limitation requirement. |
| Contract required field is null / missing | `contract_report.missing_required`, `missing_required_nested`, `type_issues` | Check `bootstrap.contract` and the template's `_contract`; provide a declared narrative/artifact value through `contract_values` only if it is non-computed. Never invent p/stat/effect/CI/n. |
| `contract_status: unverified` | `contract_report.contract_source` / required fields | No explicit contract was discovered. Check the actual case/explicit contract file names; do not treat task prose as a machine contract. If the case truly has no contract, state that limitation and do not claim satisfaction. |
| `verification_status: failed` | `verification.json` failed checks | Do not edit numbers. Fix the input/plan/contract or a genuine bug, then rerun. Common causes: source changed, ambiguous plan, unsupported method/blocked question, wrong contract field/type, missing artifact, or a statistic mismatch. |
| `verification_status: unverified` | `verification.json` unverified checks | Usually no contract facts, a blocked question, an unsupported method, or insufficient independent evidence. Resolve the cause or report the limitation honestly. |
| `require_json`/parse errors | result/plan | Keep JSON strict, UTF-8, no NaN/Infinity, no comments or trailing commas. Re-run the producing script after fixing the plan; do not hand-edit result. |
| Source hash mismatch | verification source-sha256 check | The input file changed after prepare or the plan points elsewhere. Re-run prepare/plan/execute against the intended actual file; do not bypass verification. |
| Missing `scipy` / `matplotlib` | loader/analysis exceptions or dependency versions | Install the scientific-python dependencies listed in `requirements.txt` in the environment. The platform normally provides them; record environment versions. |
| Figures absent | `figures/index.json`, `figure_errors` | A figure is optional for some plans; errors are recorded in uncertainties. Matplotlib absence should not invalidate numeric results but is a limitation. |
| Long runtime on a large file | output timing | The default uses 2000 bootstrap resamples per inferential result and recomputes independently. Stay within the platform budget; use a simpler declared method rather than dropping validation. |

## Commands for diagnosis

```bash
# prepare again if the input or plan changes
python /skills/weekly-skill/scripts/prepare_case.py --work /app/work

# execute and auto-verify
python /skills/weekly-skill/scripts/run_case.py --work /app/work --output /app/output

# re-run the independent gate (safe, updates verification/status fields)
python /skills/weekly-skill/scripts/verify_output.py --work /app/work --output /app/output
```

Inspect JSON with a small script rather than relying on terminal rendering:

```bash
python - <<'PY'
import json
r=json.load(open('/app/output/result.json',encoding='utf-8'))
print(r.get('status'), r.get('analysis_status'), r.get('contract_status'), r.get('verification_status'))
print(r.get('contract_report',{}).get('missing_required'))
print(r.get('contract_report',{}).get('missing_required_nested'))
for q in r.get('analysis_results',[]):
    print(q.get('id'), q.get('status'), q.get('method'), q.get('reason'))
PY
```

## Rules of thumb

- `analysis_status=partial` with blocked questions is not a successful analysis. Fix the plan or explicitly report why the task cannot be analysed.
- A null contract field is more honest than an invented number, but if it is a legitimate narrative field the Agent should supply it through `contract_values` and rerun.
- Verification failures are usually true signal: the raw file changed, the plan does not match the design, a fallback was invalid, or a reported contract number is not the one the verifier computed. Do not edit `result.json` to silence checks.
- Do not add credentials, model claims, platform scores or hidden/prepared data to any artifact.
- v5 limits remain: alpha 0.05/95% CI, 2×2 Fisher, no imputation/mixed/survival/equivalence/causal inference. Report them if relevant.
