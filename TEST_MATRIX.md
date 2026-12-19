# Local verification matrix — v5

Date: 2026-12-19 (local). Environment: Python 3.12.14, numpy 2.3.5, pandas 3.0.1,
scipy 1.18.1, matplotlib 3.11.2. No official hidden case files or platform
scores were used. UCI data below are public snapshots placed locally for
regression; they are not the organizer's fixed cases. The synthetic examples
are clearly labeled and are not formal answers.

The independent verifier counts below are **our local recomputation checks**,
not platform scores. Official fixed-case grading will be performed by the
platform after submission.

## P0 gate evidence

| Gate | Local evidence | Result |
|---|---|---|
| No-header/`.data` | Iris raw `.data` 150×5, Wine raw `.data` 178×14 loaded with `header_policy=no_header`; row counts preserved; model analysis recomputed | pass |
| SQLite table selection | DB with `notes` (1000 rows) and `observations` (150 rows): selected `observations`; source hash, candidates and reason recorded | pass |
| Ambiguous input handling | Synthetic text-only header and two equally scored SQLite data tables: unresolved ambiguity blocks inference; explicit `data.header_policy`/`data.table` resolution is honored | pass |
| Agent plan-first | Demo and synthetic cases run only with predeclared methods; no-method case returns `blocked`, not an inferred test | pass |
| Fallback logic | student_t→Welch/Mann-Whitney and small-sample normality fallback chains; verifier independently checks declared condition, target and final assumptions | pass |
| Dynamic contract | list, fields, properties-only, required_fields, plain map, JSON string, separate JSON/Markdown/no-extension files, Chinese aliases, type-aware effect selection, nested `primary_result`/`results[]`/`data_quality` | pass |
| Contract negatives | missing required root field, wrong type, unknown nested required field fail contract/verification; Agent-supplied computed contract values are rejected | pass / expected fail |
| Independent verification | Independent reader/formulas; p/stat/df/effect/CI/posthoc/multiplicity/n/missing/duplicate/contract/report checks | pass |
| Tamper negative examples | Changed p, effect CI, n/n_rows, contract required value, report conclusion: all caught (verifier exit 1) | pass |
| Package self-test | `python scripts/selftest.py` (offline, synthetic) | 19/19 pass |

## Final local regressions

### Public UCI snapshots (local test contract, not an official contract)

| Case | Input form | Result fields | Verification |
|---|---|---|---|
| Iris | raw no-header `.data`, 150×5 | Welch ANOVA + Pearson; n=150 | `verification_status=passed`, 51/51 checks |
| Wine | raw no-header `.data`, 178×14 | Welch ANOVA + Spearman; n=178 | passed, 51/51 |
| Concrete | header CSV, 1030×9; age binning | Welch ANOVA + Pearson | passed, 52/52 |
| Iris SQLite | DB notes 1000 rows + observations 150 | selected `observations`; n=150 | passed, 51/51 |

Test contract in these runs was a local fixture requiring `case_id`, `status`,
`p_value`, `effect_name`, `n_rows`, `sample_size`. The organizer's actual
`output_contract` is read dynamically at execution and was not available for
this local test.

### Synthetic edge cases

| Test | Key observation | Verification |
|---|---|---|
| Missing code in case metadata | `missing_codes: [-99]`; declared row missing, n reduced | passed, 39/39 |
| Missing code in dictionary text | `Missing value code: -99` parsed from dictionary | passed, 39/39 |
| Explicit duplicate exclusion | 7 raw → 6 complete rows with `exclude_exact_rows`; raw count preserved | passed, 39/39 |
| Normality fallback | student_t → Mann-Whitney after diagnostic trigger | passed, 39/39 |
| Paired t | n=30, paired effect and CI recomputed | passed, 36/36 |
| Chi-square | 2×2 synthetic table | passed, 35/35 |
| Fisher exact | 2×2 table with low expected counts | passed, 35/35 |
| Top-level Holm | two Iris questions; p_adjusted changed correctly | passed, 50/50 |
| Separate `output_contract.json` | contract discovered outside case.json | passed, 39/39 |

### Contract forms

| Form | Result |
|---|---|
| JSON Schema / list / `fields` / `required_fields` / plain mapping / properties-only / JSON string / Markdown table / no-extension file | positive fixtures passed (48–50 checks each) |
| Chinese contract (`状态`,`P值`,`效应量`,`置信区间`,`结果`,`合同报告`,`状态详情`, …) | passed, 49/49 |
| Type-aware English contract (`effect_size` as string, `results` array, `summary` string, etc.) | passed, 50/50 |
| Nested contract (`primary_result`, `results[]`, `data_quality`, nested `effect_size`) | passed, 50/50 |
| Missing required field / wrong type / nested missing | failed as expected (47/49, 47/50, 48/50 pass checks) |
| Agent tries to fill computed `p_value` | Agent value rejected; engine value retained; passed, 49/49 |

### Methods

| Method | Verification |
|---|---|
| Student t, Welch t, one-way ANOVA, Welch ANOVA, Kruskal-Wallis | passed (40–41 checks each) |
| Mann-Whitney U | passed (edge cases) |
| Pearson, Spearman | passed (Iris/Wine) |
| Paired t, Wilcoxon signed-rank | passed (36 checks each) |
| Chi-square, Fisher exact | passed (35 checks each) |
| One-way ANOVA and Kruskal posthoc | independent posthoc effects/CIs and Holm p recomputed; passed |
| Tukey HSD posthoc | independent pairwise difference, q, studentized-range p and CI recomputed; passed, 40/40 |

### Failure-mode checks

| Scenario | Outcome |
|---|---|
| No plan | analysis partial, no inferred tests, verification fails/unverified |
| No method | question blocked with explicit reason; not silently tested |
| Header/SQLite ambiguity | template leaves the ambiguity visible; unresolved plan blocks inference |
| Contract absent | contract_status unverified; not falsely claimed complete |
| Blocked question / unsupported method | verification unverified/failed, not passed |
| Altered p, CI, n, contract value, report conclusion | verifier exit 1 and failed status |

## Reproduce locally

```bash
python /skills/weekly-skill/scripts/selftest.py
```

This self-test is offline and uses synthetic data only. The larger UCI/edge/
tamper suites used local test scripts and local data snapshots; they are
recorded here as development evidence and are not included as prepared
answers. A final package identity/size/secret check is run by the local
`check_package.py` before submission; its result is recorded in the submission
log, not in this file. No platform score is claimed.
