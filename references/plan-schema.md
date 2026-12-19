# Plan schema (v5)

The plan is the Agent's pre-declaration. It is read from `/app/work/analysis_plan.json` (or `--plan`). If the case supplies a complete plan, `prepare_case.py` writes it to this path; otherwise the Agent must create it from `analysis_plan.template.json`.

## Top-level fields

| Field | Required | Meaning |
|---|---:|---|
| `schema_version` | yes | `"5.0"` |
| `case_id` | yes | Must match `bootstrap.case_id`; a mismatch is reported and the bootstrap id is used. |
| `plan_source` | no | `agent` or `case` (provenance only). |
| `data` | no | `source_path`, `source_sha256`, `table`, `header_policy`. Omit or copy from the template to use the prepared selection. |
| `derive` | no | Numeric binning rules (see below). |
| `group_order` | no | Preferred level orders per grouping column (exact, case-insensitive, or substring matching). |
| `research_questions` | yes | The executable questions. |
| `multiple_comparison` | no | `none` (default), `holm`, or `bh` across executed inferential questions. |
| `duplicate_policy` | no | Default for all questions; `preserve_and_report` (default) or `exclude_exact_rows`. A question's own value overrides. `clean.duplicate_policy` is also accepted. |
| `contract_values` | no | Agent-supplied values for declared, non-computed contract fields only. |
| `unresolved_questions` | no | Questions that could not be legitimately predeclared; these are not executed. |

`data` can be changed only with evidence; `prepare_case.py` records candidates. If a different source is chosen, it is re-read and hashed. The verifier uses the source recorded in the final `input_provenance`.

### `derive`

Each rule is a numeric binning rule:

```json
{"new_column": "age_group", "from": "age", "bins": [0, 20, 40, 60, 120],
 "labels": ["0-20", "20-40", "40-60", "60-120"], "right": false, "include_lowest": true}
```

The derived column is part of the analysis and of `cleaned_table.csv`; raw rows are preserved in `raw_snapshot.csv`. Missing values in the source remain missing.

### `group_order`

```json
{"species": ["Iris-setosa", "Iris-versicolor", "Iris-virginica"]}
```

The executor matches exact labels first, then case-insensitive/substring labels; remaining observed labels are added in natural order. The verifier reconstructs the same order and checks it against the result.

## Research-question fields

| Field | Required | Meaning |
|---|---:|---|
| `id` | yes | Stable question id, unique in the plan. |
| `role` | no | `primary`, `secondary`, `exploratory`. The primary question drives the root `primary_result`; the first inferential result is used if none is marked primary. |
| `objective` | no | Human-readable task question; copied to report/key findings. |
| `type` | yes | `group_compare`, `correlation`, `paired`, `categorical_association`, or `descriptive`. |
| `method` | yes | One of the supported methods in the table below. Missing/unsupported = blocked. |
| `outcome` / `group` | by type | For `group_compare`; `outcome` must be numeric after coercion, `group` a grouping column. |
| `x` / `y` | by type | For `correlation` and `paired`; for `categorical_association`, `x` (or `outcome`) and `y` (or `group`) are the two categorical columns. |
| `paired_by` | no | Recorded; v5 executes wide paired columns. |
| `fallbacks` | no | List of `{condition, method}` declarations. |
| `alpha` | yes for inference | Must be 0.05 in v5. |
| `ci_level` | yes for inference | Must be 0.95 in v5. |
| `posthoc` | no | In-group pairwise policy for 3+ groups: `holm` (default), `tukey` (one-way ANOVA only), `welch`, `welch_holm`, or `none`. |
| `multiple_comparison` | no | Used as a question-level posthoc fallback if `posthoc` is omitted (the top-level `multiple_comparison` controls cross-question p correction). |
| `duplicate_policy` | no | Overrides the top-level duplicate policy for this question. |
| `missing_policy` | no | Recorded; complete-case is always used on the required variables of the question. |
| `assumption_checks` / `assumptions` | no | Advisory labels; actual diagnostics are computed regardless. |
| `effect_size` | no | Advisory label; effect size is fixed by the selected method. |
| `plots` | no | Advisory; the engine chooses a defensible plot by analysis type (boxplot for group comparisons, scatter for correlations/paired, histogram fallback for outcomes) and records purpose/selection reason. |

`alpha`, `ci_level`, and `method` are enforced. A question with an unsupported method, missing method, unresolved variables or incompatible group count is returned as `blocked` with a reason; it is never silently tested another way.

## Supported methods and preconditions

| Method | Family | Preconditions checked |
|---|---|---|
| `student_t` | 2-group | zero variance, variance equality, normality |
| `welch_t` | 2-group | zero variance, normality |
| `mann_whitney_u` | 2-group | none |
| `anova_oneway` | 3+ group | zero variance, variance equality, normality |
| `welch_anova` | 3+ group | zero variance, normality |
| `kruskal_wallis` | 3+ group | none |
| `pearson_r` | correlation | none formal; linearity/outlier sensitivity is diagnostic/visual |
| `spearman_rho` | correlation | none formal; monotone association is the model |
| `paired_t` | paired | zero variance, normality of differences |
| `wilcoxon_signed_rank` | paired | none |
| `chi_square` | categorical | expected counts <5 |
| `fisher_exact` | categorical | not 2x2 (only 2x2 implemented) |
| `descriptive_only` | descriptive | none |

Normalities use Shapiro-Wilk for 3≤n≤5000 per group and D'Agostino for n>5000. The default `normality_rule` is `clt_n30`: when every group has n≥30, normality is not treated as a blocking condition. Set `normality_rule` at the top level or per question to `strict` or `none` to change this. The diagnostics and flags are stored per result.

## Fallbacks

Conditions: `normality_not_met`, `variance_not_equal`, `zero_variance`, `expected_counts_below_5`. Only conditions required by the current method can trigger a fallback. The executor walks the first declared matching fallback, checks that it is valid for the question type and group count, and records each step in `fallbacks_applied`. A chain with no declared fallback for a triggered condition is blocked; it never changes methods based on the main p-value.

Recommended patterns:

```json
"fallbacks": [
  {"condition": "variance_not_equal", "method": "welch_t"},
  {"condition": "normality_not_met", "method": "mann_whitney_u"}
]
```

For multi-group ANOVA use `variance_not_equal -> welch_anova` and `normality_not_met -> kruskal_wallis`. For paired t use `normality_not_met -> wilcoxon_signed_rank`. For 2×2 chi-square use `expected_counts_below_5 -> fisher_exact`. There is no automatic substitute for `zero_variance`; a constant group must be handled by design change or reported as a limitation.

Group count compatibility is enforced: two-group methods for 2 groups; multi-group methods for 3+ groups. `fisher_exact` is blocked outside 2×2. `welch_t`/`welch_anova` do not require variance equality.

## Posthoc and multiplicity

- Top-level `multiple_comparison` applies to the executed inferential questions' `p_raw` values, setting each result's `p_adjusted` and `p_adjustment`. `none` leaves `p_adjusted == p_raw`.
- For 3+ group questions, posthoc is computed only if the policy is not `none`; default is `holm`.
- Holm posthoc uses the pair-test p-value and reports `p_holm`; Kruskal pairwise p-values use Mann-Whitney; ANOVA uses Student pair tests by default, Welch pair tests when requested (`welch`/`welch_holm`) or when the selected method is Welch ANOVA; Kruskal reports both t and Mann-Whitney pair evidence but adjusts with Mann-Whitney by default.
- Pairwise effects/CIs are reported and independently verified; the verifier recomputes them.
- Tukey HSD is available for one-way ANOVA. It uses the studentized-range distribution and Tukey-Kramer CI; the verifier checks Tukey pair p-values.

## Example

```json
{
  "schema_version": "5.0",
  "case_id": "example-case",
  "plan_source": "agent",
  "data": {"header_policy": "no_header", "table": null},
  "multiple_comparison": "holm",
  "research_questions": [
    {"id": "RQ1", "role": "primary", "type": "group_compare", "outcome": "petal_length",
     "group": "species", "method": "welch_anova",
     "fallbacks": [{"condition": "normality_not_met", "method": "kruskal_wallis"}],
     "alpha": 0.05, "ci_level": 0.95, "posthoc": "holm",
     "duplicate_policy": "preserve_and_report", "missing_policy": "complete_case"},
    {"id": "RQ2", "type": "correlation", "x": "petal_length", "y": "petal_width",
     "method": "pearson_r", "alpha": 0.05, "ci_level": 0.95}
  ]
}
```

Unknown plan fields are ignored; `_`-prefixed fields in the template are informational. Do not put computed results (p, statistic, CI, n) in `contract_values`; they are rejected as Agent values and calculated by the engine or left missing with a reason.
