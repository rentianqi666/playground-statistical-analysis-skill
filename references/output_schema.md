# `result.json` 字段表（与 `scripts/analyze.py` / `scripts/lib/result.py` 一致）

顶层固定：`case_id`、`status`（`complete` / `partial` / `failed`）、`generated_at_utc`。

| 字段 | 内容 |
|-|-|
| `analysis` | `design`、`primary_test`、`alpha`、`multiple_comparison`、`selection_rule` |
| `data.source` | `path`、`sha256`、`loader`、`rows`、`columns`、`sheet`、`tables`、`queries` |
| `data.dictionary` | case.json 中字段字典文本（截断）与条数 |
| `data.units` | 每个变量识别到的单位（未识别为 null） |
| `data.variable_types` | `numeric`、`categorical`、`id_like_excluded` |
| `cleaning` | `na_tokens`、`coercion`、`duplicates`、`missing`、`outliers`、`rules_applied`、`sensitivity_outliers` |
| `descriptive.numeric` | 每变量：`n`、`n_missing`、`unit`、`mean`、`sd`、`median`、`q1`、`q3`、`iqr`、`min`、`max`、`cv`、`range`、`skewness`、`kurtosis_excess`、`shapiro` |
| `descriptive.categorical` | 每变量：`n`、`n_missing`、`levels[]`（`level`、`count`、`proportion`） |
| `assumptions` | `normality`（每组 `W`、`p`、`all_groups_normal_at_alpha`）、`variance`（Levene `p`） |
| `inference.primary` | 见下 |
| `inference.others[]` | 其它 `outcome × group` 比较：`outcome`、`group`、`result` |
| `inference.correlations[]` | `x`、`y`、`result`、`p_holm` |
| `inference.categorical_associations[]` | `a`、`b`、`result`、`p_holm` |
| `effect_sizes` | `primary`、`rank_biserial`、`group_eta_squared`、`omega_squared`、`epsilon_squared`、`definition` |
| `confidence_intervals` | `level`、`primary_effect_ci`、`primary_mean_difference_ci`、`interpretation` |
| `uncertainty` | `units_ambiguous`、`multiple_tests_family`、`bootstrap`、`alpha`、`design_note` |
| `limitations[]` | 每条限制一句，`status=partial/failed` 时必有 |
| `human_confirmation[]` | 需要人工确认的环节（单位、配对、主键重复等） |
| `sources` | `case_json`、`task_md`、`data_file`、`data_sha256`、`task_contract_excerpt`、`dictionary_entries`、`discovery_notes` |
| `change_log[]` | 本次分析实际执行的步骤（按顺序） |
| `qa` | `raw_rows`、`clean_rows`、`duplicates_removed`、`zero_imputation_used`、`missing_values_imputed`、`assumption_checks_present`、`effect_size_present`、`confidence_interval_present`、`multiple_comparison_correction`、`deterministic_design`、`checks[]` |
| `contract` | `required_fields`、`present[]`、`missing[]`、`coverage`、`note` |
| `run_manifest` | `command`、`argv`、`seed`、`python`、`versions`、`started_utc`、`rounding`、`determinism` |
| `artifacts` | 各产物相对路径（`cleaned_data`、`descriptive_table`、`inference_table`、`cleaning_log`、`run_meta`、`report`、`figures`、`logs`） |
| 顶层别名 | `n`、`mean`、`sd`、`median`、`p_value`、`effect_size`、`effect_size_name`、`ci_lower`、`ci_upper`、`test`、`conclusion` |

## `inference.primary` 子结构

- 两组：`ttest_welch`（`t`、`df`、`p`）、`ttest_student`、`mann_whitney`（`U`、`p`）、
  `mean_difference`（`estimate`、`ci95`、`se`、`df`）、`effect_size`（`name`、`value`、
  `ci95`、`direction`）、`rank_biserial`、`primary_test`、`normality`、`variance`、
  `outcome`、`group`、`n_analyzed`；
- 多组：`anova`、`welch_anova`、`kruskal_wallis`、`ss_between`、`ss_within`、`ss_total`、
  `eta_squared`、`omega_squared`、`epsilon_squared`、`posthoc`（`tukey` 或
  `pairwise_welch_holm` / `pairwise_mann_whitney_holm`）、`primary_test` 等。

## 契约核验

`contract.required_fields` 来自 `task.md` 中“输出契约 / output_contract / 必须字段”
等段落，以及命令行 `--contract-fields`。逐项检查：顶层存在 → 记为
`location=top_level`；嵌套存在 → 记为嵌套路径；都不存在 → `missing`，
同时写入 `limitations` 与 `human_confirmation`，**绝不伪造数值**。

