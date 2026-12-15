# `result.json` 字段表（与 `scripts/analyze.py` / `scripts/lib/result.py` 一致）

顶层固定：`case_id`、`status`（`complete / partial / failed`）、`generated_at_utc`、
`primary_result`。

| 字段 | 内容 |
|-|-|
| `primary_result` | **唯一主检验记录**：`test`、`statistic_name`、`statistic`、`df`、`p_raw`、`p_adjusted`（全局 Holm）、`estimand`、`effect_size{name,value,ci95}`、`selection_reason`、`assumption_summary` |
| `analysis` | `design`（`independent group comparison` / `paired comparison` / `descriptive + correlation`）、`primary_test`、`alpha`、`multiple_comparison`、`selection_rule`、`paired` |
| `data.source` | `path`、`sha256`、`loader`、`rows`、`columns`、`sheet`、`tables`、`queries`、`table_selection`（`semantic_match` 或 `largest_table`）、`table_candidates`（含语义得分与行数） |
| `data.dictionary` | case.json 字段字典文本与条数 |
| `data.units` | 每个变量识别到的单位（未识别为 null） |
| `data.variable_types` | `numeric`、`categorical`、`group_like_numeric`（数值型类别编码）、`id_like_excluded` |
| `cleaning.na_tokens` | `na_tokens_replaced` + `extra_missing_codes_from_dictionary_or_cli` |
| `cleaning.coercion` | `coerced_numeric`、`coercion_failures`、`unit_stripped`、`percent_to_proportion`、`scale_changes` |
| `cleaning.duplicates` | `exact_duplicates_removed`、`duplicate_ids`（同编号多行）、`sensitivity_kept_duplicates` |
| `cleaning.missing` | `per_column`、`rows_with_any_missing`、`per_column_rate` |
| `cleaning.dropped_rows` | listwise 删除规则、参与变量、删除行数 |
| `cleaning.outliers` | `flag_semantics`（单规则/共识）、每列计数与样本值 |
| `cleaning.sensitivity_outliers` | 剔除共识异常后的组均值参考 |
| `descriptive.numeric` | 每变量：`n`、`n_missing`、`unit`、`mean`、`sd`、`median`、`q1`、`q3`、`iqr`、`min`、`max`、`cv`、`skewness`、`kurtosis_excess`、`shapiro` |
| `descriptive.categorical` | 每变量：`n`、`n_missing`、`levels[]` |
| `assumptions` | `normality`（每组 W/统计量、p、`normal_at_alpha`、`all_groups_normal_at_alpha`）、`variance`（Levene）、`zero_variance` |
| `inference.primary` | 主检验完整证据（见下） |
| `inference.primary_result` | 同顶层 `primary_result` |
| `inference.others[]` | 其它 `outcome × group` 比较 |
| `inference.correlations[]` | `x`、`y`、`result`、`p_holm`、`p_global_holm` |
| `inference.categorical_associations[]` | `a`、`b`、`result`（含 `primary_test`/`primary_p`）、`p_holm`、`p_global_holm` |
| `inference.paired` | 配对分析完整证据（若启用） |
| `inference.global_holm` | `method`、`family_size`、`rule` |
| `effect_sizes` | `primary`（绑定主检验）、`primary_name`、`rank_biserial`、`group_eta_squared{,_ci95}`、`omega_squared`、`epsilon_squared{,_ci95}`、`definition` |
| `confidence_intervals` | `level`、`primary_effect_ci`、`primary_mean_difference_ci`、`interpretation` |
| `uncertainty` | `units_ambiguous`、`multiple_tests_family`、`bootstrap`、`alpha`、`design_note`、`zero_variance_groups` |
| `limitations[]` / `human_confirmation[]` | 限制与待确认事项（`partial/failed` 必有） |
| `sources` | `case_json`、`task_md`、`data_file`、`data_sha256`、`task_contract_excerpt`、`contract_sources`、`input_discovery`、`missing_codes_used`、`dictionary_entries`、`discovery_notes` |
| `change_log[]` | 本次实际执行的步骤（按顺序） |
| `contract` | `required_fields`、`present[]`、`missing[]`、`unmapped[]`、`type_issues[]`、`parse_status`、`coverage`、`note` |
| `qa` | `raw_rows`、`clean_rows`、`duplicates_removed`、`zero_imputation_used`、`missing_values_imputed`、`assumption_checks_present`、`zero_variance_recorded`、`effect_size_present`、`confidence_interval_present`、`primary_result_present`、`alias_p_matches_primary_result`、`alias_effect_matches_primary_result`、`p_zero_preserved`、`alpha_used`、`multiple_comparison_correction`、`global_holm_present`、`deterministic_design`、`primary_conclusion_visible` |
| `run_manifest` | `command`、`argv`、`seed`、`python`、`versions`、`started_utc`、`rounding`、`determinism` |
| `artifacts` | 各产物相对路径（含 `audit_report`） |
| 顶层别名 | `n`、`mean`、`sd`、`median`、`p_value`、`effect_size`、`effect_size_name`、`ci_lower`、`ci_upper`、`test`、`conclusion` —— 全由 `primary_result` 派生 |

## `inference.primary` 子结构（按设计）

- 两组（k=2）：`ttest_welch`、`ttest_student`、`mann_whitney`、`mean_difference`、
  `effect_size`（Hedges g）、`rank_biserial`、`effect_size_primary`（与主检验绑定）、
  `estimation`（`estimand`）、`normality`、`variance`、`zero_variance`、`primary_test`、
  `outcome`、`group`、`n_analyzed`、`primary_result`。
- 多组（k≥3）：`anova`、`welch_anova`、`kruskal_wallis`、`ss_*`、`eta_squared`、
  `omega_squared`、`epsilon_squared`、`eta_squared_ci95`、`epsilon_squared_ci95`、
  `posthoc`（`tukey` 或 `pairwise_welch_holm` / `pairwise_mann_whitney_holm`）、`estimand`、
  `effect_size_primary`、`primary_test`。
- 配对：`design=paired`、`n_pairs`、`diff_mean`、`diff_sd`、`diff_median`、`paired_t`、
  `wilcoxon`、`mean_difference`（配对 CI）、`median_difference`（bootstrap CI）、
  `effect_size_dz`、`rank_biserial`、`effect_size_primary`、`estimand`、`primary_test`。

## 契约核验

- 字段来源：`task.md` 关键词段、Markdown 表格、```json 代码块、JSON Schema
  `required`/`properties`、`"required":[...]` 片段；`case.json` 的 `output_contract` /
  `required` / `properties`；命令行 `--contract-fields`。
- 逐个检查：顶层存在（`location=top_level`）→ 嵌套存在 → 都没有 → `missing`/`unmapped`；
  数值型别名做类型检查（`type_issues`）；
- 缺失字段写入 `limitations` 与 `human_confirmation`，**绝不伪造数值**；
- 无法解析到任何字段时 `parse_status=no_machine_readable_contract`，仍保留完整证据与别名。
