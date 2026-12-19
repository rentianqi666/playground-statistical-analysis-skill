---
name: rigorous-case-stats
description: Plan-first statistical analysis with independent verification for scientific cases under /input. Prepare the actual case, data dictionary and output_contract; make the Agent predeclare a method-and-fallback analysis plan; execute descriptive and inferential statistics with effect sizes and 95% CIs; support raw/headerless CSV, TSV, .data, Excel/JSON and read-only SQLite; fill required output_contract fields (including nested and Chinese aliases); and verify every reported statistic by an independent scipy/numpy recomputation from the raw file. Use for research tables, missing/duplicate/outlier handling, group comparisons, correlations, paired tests, categorical association, and reproducible result.json/report/figures. Do not use hidden data or prepared answers, and do not switch methods after seeing p-values.
---

# rigorous-case-stats (v5)

This skill turns the actual `/input/case.json`, `/input/task.md`, dictionaries and data files into a verified `/app/output/result.json`. It is deliberately plan-first: **no inferential method is guessed**. The Agent writes a small `analysis_plan.json`; the analyzer computes it; a separate verifier re-reads the raw input and recomputes every supported test, effect size and CI.

Use the actual files. Never assume column names, units, header presence, table names, method choices or contract fields from labels alone.

## Non-negotiable workflow

Run from any directory; the scripts resolve their own module paths.

### 1. Prepare the case

```bash
python /skills/weekly-skill/scripts/prepare_case.py --work /app/work
```

Defaults: input `/input`, work `/app/work`. It writes:

- `/app/work/bootstrap.json` — case text, selected data source, hash, loader/header evidence, SQLite table-selection evidence, columns/aliases, dictionary units and missing codes, the discovered `output_contract`, diagnostics, and any case-provided plan.
- `/app/work/data_snapshot.csv` — the raw rows/components as loaded (no row deletions).
- `/app/work/analysis_plan.template.json` — a working plan with supported methods and any case-provided questions.
- `/app/work/analysis_plan.json` only if the case already supplied a complete, valid plan (all questions have supported methods).

Read `bootstrap.json` and the template before writing the plan. Do not run a legacy v4 script; this skill has no `analyze.py`.

**Resolve ambiguity before inferential work.** If `bootstrap.data.header_policy_inferred == "ambiguous"` (or `bootstrap.data.sqlite_table_selection.status == "ambiguous"`), inspect `data_snapshot.csv` / the SQLite evidence and set `data.header_policy` (`header` or `no_header`) or `data.table` explicitly. If you leave it unresolved, or the template leaves `"ambiguous"`, execution stops inferential questions instead of silently guessing.

### 2. Write the Agent plan

Write `/app/work/analysis_plan.json` (edit the template or the case-supplied plan). Every question you want analysed **must** have a supported `method`. No plan or no method means no inferential result — it is a hard block, not a fallback.

Minimal plan shape:

```json
{
  "schema_version": "5.0",
  "case_id": "<from bootstrap.json>",
  "plan_source": "agent",
  "data": {
    "source_path": "<from bootstrap.data.source_path>",
    "source_sha256": "<from bootstrap.data.source_sha256>",
    "table": null,
    "header_policy": "header"
  },
  "derive": [],
  "group_order": {},
  "multiple_comparison": "none",
  "contract_values": {},
  "research_questions": [
    {
      "id": "RQ1",
      "role": "primary",
      "objective": "<the task's research question>",
      "type": "group_compare",
      "outcome": "value",
      "group": "group",
      "method": "welch_anova",
      "fallbacks": [
        {"condition": "normality_not_met", "method": "kruskal_wallis"}
      ],
      "alpha": 0.05,
      "ci_level": 0.95,
      "posthoc": "holm",
      "duplicate_policy": "preserve_and_report",
      "missing_policy": "complete_case"
    }
  ]
}
```

Plan rules:

- Use variables by their actual `bootstrap.columns` names or declared aliases. Do not use a numeric-coded class as a continuous outcome.
- Choose the method from the task/design and the actual diagnostics **before** execution. Never choose or switch on the main p-value.
- Fallbacks are declarations, not post-hoc choices. A fallback runs only when its declared condition is true in diagnostics.
- Only `alpha=0.05` and `ci_level=0.95` are supported in this version. A task demanding a different level must be reported as a limitation/blocked requirement, not silently relabelled.
- Use `role: "primary"` for the question whose result should drive the root contract fields (`p_value`, `effect_size`, `effect_name`, etc.).
- Put narrative or artifact values that the scripts cannot compute in `contract_values` **only** if the contract declares those fields. Never put `n`, `p_value`, statistics, effect sizes, CIs, `status`, or verification fields there; the scripts reject computed Agent values.
- `derive` supports numeric binning: `{new_column, from, bins, labels, right, include_lowest}`. `group_order` uses a group-column name and ordered level list.
- `multiple_comparison` is `none`, `holm`, or `bh` and applies across the executed questions. For a 3+ group question use `posthoc` (`holm` default, or `tukey` for one-way ANOVA); `posthoc:"none"` for no within-question pairs.
- Keep `data` as prepared unless the Agent has a documented reason and the candidate-list evidence supports a change. A changed source is re-read and hashed.

### 3. Execute — the default includes independent verification

```bash
python /skills/weekly-skill/scripts/run_case.py --work /app/work --output /app/output
```

This re-reads the raw source, executes the plan, and invokes `verify_output.py` by default. It writes:

- `result.json` — root contract fields plus the canonical result, status and evidence.
- `report.md`, `cleaned_table.csv`, `raw_snapshot.csv`, `descriptive.csv`, `figures/`, `analysis_plan.json`, `run.json`, `verification.json`.

**Do not stop merely because the command exits 0.** Read `result.json`. For a final deliverable require:

- `verification_status == "passed"` and `status == "ok"` (or an honest `partial` with an explicit reason if a real limitation remains).
- every originally required contract field is present at the root; `contract_status == "complete"` unless it is genuinely unknown/partial.
- no `blocked` research question unless the task genuinely cannot be analysed; blocked questions are not silently considered success.

If verification is `failed` or `unverified`, read `verification.json` and the `contract_report` / question `reason` fields, fix the plan/input/contract issue, and re-run. Never hand-edit numeric fields in `result.json`. `--no-verify` exists only for local debugging.

### 4. Final readback

```bash
python /skills/weekly-skill/scripts/verify_output.py --work /app/work --output /app/output
```

is safe to run again and is the final gate. The verifier independently re-reads the raw file, recomputes supported statistics/effects/CIs, checks the method/fallback chain, row and missing accounting, required and nested contract fields, artifacts, report conclusions, and strict JSON. It marks unsupported methods, blocked questions, ambiguous unresolved inputs, or missing contract facts as `unverified`/`failed` rather than pretending.

## Supported methods

| Question type | Methods | Notes |
|---|---|---|
| Group comparison, 2 groups | `student_t`, `welch_t`, `mann_whitney_u` | Student t requires equal variance and approximate normality; Welch only normality; MW is rank-based. |
| Group comparison, 3+ groups | `anova_oneway`, `welch_anova`, `kruskal_wallis` | One-way ANOVA requires equal variance + approximate normality; Welch requires normality; Kruskal is rank-based. |
| Correlation | `pearson_r`, `spearman_rho` | Pearson linearity/outliers are assessed visually/diagnostics; no formal gate in this version. Spearman is monotone only. |
| Paired | `paired_t`, `wilcoxon_signed_rank` | Paired t checks the difference distribution; Wilcoxon is signed-rank. |
| Categorical association | `chi_square`, `fisher_exact` | Fisher exact is implemented for 2x2 only. |
| Descriptive | `descriptive_only` | No inferential test. |

Fallback condition names: `normality_not_met`, `variance_not_equal`, `expected_counts_below_5`, `zero_variance`. Recommended declarations:

- `student_t`: `variance_not_equal -> welch_t`, `normality_not_met -> mann_whitney_u`
- `welch_t`: `normality_not_met -> mann_whitney_u`
- `anova_oneway`: `variance_not_equal -> welch_anova`, `normality_not_met -> kruskal_wallis`
- `welch_anova`: `normality_not_met -> kruskal_wallis`
- `paired_t`: `normality_not_met -> wilcoxon_signed_rank`
- `chi_square` (2x2): `expected_counts_below_5 -> fisher_exact`

If an assumption condition is true for a declared method and no matching fallback exists, the question is **blocked**; resolve it in the plan rather than ignoring it. `zero_variance` has no automatic robust substitute.

Effect sizes and 95% CIs are selected with the method (Hedges' g, rank-biserial r, eta-squared/epsilon-squared with bootstrap CI, Pearson/Spearman with appropriate CI, Cohen's d_z, matched-pairs rank-biserial, Cramér's V, odds ratio). See `references/methods-and-interpretation.md` for formulas and limits.

## Data evidence rules

- **Header/raw**: headerless `.data`, `.txt`, `.csv`, `.tsv` are supported; the adapter detects numeric-dominant headers, preserves raw rows, and reports the policy and evidence. `header_policy_inferred=="ambiguous"` must be resolved in the plan.
- **SQLite**: read-only (`mode=ro`); declared/table hints, task-column semantics, numeric columns and row counts choose the table; notes/readme/provenance tables are skipped. The selected table, candidates and reason are recorded. Ambiguous selection must be resolved with `data.table`.
- **Missing**: common NA tokens plus explicit case/dictionary missing codes are replaced with missing; no imputation; each analysis uses complete cases and logs `n_rows_excluded_missing`. Unknown codes are not guessed.
- **Duplicates**: exact duplicates are preserved by default; `duplicate_policy:"exclude_exact_rows"` removes them only when the plan/task justifies it and records the count. Never remove duplicated subjects merely to raise n.
- **Outliers**: IQR 1.5x and MAD robust z > 3.5 flags are reported with counts; rows are not removed.
- **Units**: dictionary units are attached to reported descriptives; units are never inferred from file/dataset names.
- **Provenance**: source hash, row/column counts, header/table evidence, seed, environment versions, changes and verification checks are written to artifacts.

## Dynamic output_contract

The contract may be in `case.json` (`output_contract` top-level or nested, or a path/file reference), or in an explicitly named file such as `output_contract.json`, `output_contract.md`, `output-contract.md`, `output-contract` (no extension), `contract.json`/`.md`/`.txt`, including nested input folders. The parser supports JSON Schema (`properties`/`required`), `required_fields`/`optional_fields`, `fields`, plain field maps, lists of field names/objects, JSON strings, Markdown/plain field tables, and nested object/array schemas. Properties not listed in `required` are optional.

The scripts fill root required fields from system/computed results using English and Chinese semantic aliases and type-aware candidate selection; nested objects/arrays are adapted recursively. Required fields that cannot be mapped are written as `null` with a `missing_reason`, and the contract/status is marked partial. **Never invent a missing scientific value.** If a required field is narrative/artifact-only and not automatically mappable, add it to `contract_values` in the plan; computed fields are refused as Agent input. Read `bootstrap.contract` and the template's `_contract` block for the actual required fields and types.

`contract_status` is one of `complete`, `partial`, `unverified`. No explicit contract means `unverified`; do not claim it is satisfied. Lifecycle aliases (e.g. Chinese `状态`, `验证`, `合同报告`) are synchronized after verification.

## Status and failure handling

- `analysis_status`: `complete` (all planned questions ok), `partial` (some blocked/unknown/no plan), `failed` (no usable data).
- `contract_status`: `complete`, `partial`, or `unverified`.
- `verification_status`: `passed`, `failed`, or `unverified`.
- Root `status`: overall contract-aware status; after verification it is `ok` only when analysis/contract are complete and verification passed.

If a question is `blocked`, the reason is explicit. Typical fixes:

| Reason | Fix |
|---|---|
| `missing method; Agent must predeclare the method` | Fill `method` in the plan. |
| `header policy is ambiguous` | Set `data.header_policy` after inspecting the data. |
| `SQLite table selection is ambiguous` | Set `data.table` after inspecting the table selection evidence. |
| `assumption condition(s) ... not met and no declared fallback` | Choose a method that fits the design/diagnostics or declare a supported fallback; do not ignore the check. |
| `v5 currently supports alpha=0.05 and 95% CIs only` | Use the supported level or report the task requirement as a limitation. |
| Required contract field left null | Add the narrative value through `contract_values` if legitimate; otherwise report the limitation. Do not fabricate numbers. |
| `x/y column could not be resolved` | Use the actual column/alias from `bootstrap.columns`. |

No data, no contract, unsupported methods, ambiguous unresolved headers/tables and missing required facts are each reported honestly. Do not substitute prepared answers.

## Output set and restrictions

Under `/app/output` the normal deliverables are `result.json`, `report.md`, `cleaned_table.csv`, `raw_snapshot.csv`, `descriptive.csv`, `figures/`, `analysis_plan.json`, `run.json`, `verification.json` and verification stdout/stderr logs when present. `result.json` is strict JSON (no NaN/Infinity) and records required contract fields at the root.

Limits of this version: alpha 0.05/95% CIs only; Fisher 2x2; no multiple imputation; no clustered/longitudinal/mixed models; no survival or equivalence tests; no causal inference; `paired_by` is recorded but this version expects wide paired columns; method selection is driven by the predeclared plan, not automatically discovered. State these limits rather than implying coverage.

Do not copy other submissions, use hidden data, download data at runtime, fabricate scores/versions or place credentials in any artifact. Use only the actual case files and the scripts in this skill.

## Files and references

- `scripts/prepare_case.py` — step 1.
- `scripts/run_case.py` — step 3 (auto-verifies by default).
- `scripts/verify_output.py` — independent verifier / step 4.
- `scripts/lib/case_adapter.py` — input discovery, header/SQLite/missing/contract parsing.
- `scripts/lib/plan_exec.py`, `stats_core.py`, `clean.py`, `figures.py` — plan execution and analysis.
- `scripts/lib/verify_math.py` — independent scipy/numpy formulas.
- `references/plan-schema.md` — full plan field/fallback details.
- `references/data-and-contract.md` — input, header/SQLite, missing, contract forms and mapping.
- `references/methods-and-interpretation.md` — methods, effects, CIs, multiplicity and interpretation limits.
- `references/verification-and-reproducibility.md` — verifier checks, tolerances, deterministic seeds and tamper tests.
- `references/troubleshooting.md` — failure modes and recovery.
- `examples/minimal_demo/` — synthetic illustrative input, plan, and labeled illustrative output.
