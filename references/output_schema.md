# `result.json` 字段表（与 `scripts/analyze.py` / `scripts/lib/result.py` 一致）

顶层固定：`case_id`、`status`（= `analysis_status`，`complete / partial / failed`）、
`contract_status`（`complete / partial / unknown`）、`delivery_status`（`complete / partial / failed`）、
`headline_mode`（`legacy_compat` / `primary` / `correlation`）、`generated_at_utc`、
`primary_result`、`legacy_result`。

| 字段 | 内容 |
|-|-|
| `primary_result` | **统计上选中的主检验记录**：`test`、`statistic_name`、`statistic`、`df`、`p_raw`、`p_adjusted`（全局 Holm）、`estimand`、`effect_size{name,value,ci95}`、`sample_size`、`outcome`、`group`、`conclusion`、`ci_status`（computed/not_computed）、`selection_reason`、`assumption_summary` |
| `legacy_result` | **完整 legacy 兼容口径**：`test`、`p_raw`、`effect_size{name,value,ci95}`、`ci95`、`ci_status`、`sample_size`、`outcome`、`group`、`conclusion`、`source`（ttest_welch/anova/…/correlation）、`selection_rule`、`note`；仅在存在 legacy 检验时有值 |
| `analysis` | `design`（`independent group comparison` / `paired comparison` / `descriptive + correlation`）、`primary_test`、`alpha`、`multiple_comparison`、`selection_rule`、`paired`、`parameter_sources{group,target}`、`headline_mode`、`headline_note` |
| `data.source` | `path`、`sha256`、`loader`、`rows`、`columns`、`sheet`、`tables`、`queries`、`table_selection`（`semantic_match` 或 `largest_table`）、`table_candidates`（含语义得分与行数） |
| `data.dictionary` | case.json 字段字典文本与条数 |
| `data.units` | 每个变量识别到的单位（未识别为 null） |
| `data.variable_types` | `numeric`、`categorical`、`group_like_numeric`（数值型类别编码）、`group_like_used`（task.md 点名并实际用于默认分组的列）、`id_like_excluded` |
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
| `sources` | `case_json`、`task_md`、`data_file`、`data_sha256`、`task_contract_excerpt`、`contract_sources`、`contract_files`、`contract_document`、`input_discovery`、`missing_codes_used`、`dictionary_entries`、`discovery_notes` |
| `change_log[]` | 本次实际执行的步骤（按顺序） |
| `contract` | `required_fields`、`optional_fields`、`present[]`（含 `match`: exact/nested/alias/normalized 与 `value`）、`mapped[]`、`emitted_from_alias[]`、`missing[]`、`unmapped[]`、`type_issues[]`、`optional_present[]`、`optional_missing[]`、`parse_status`、`coverage`、`note` |
| `qa` | `raw_rows`、`clean_rows`、`duplicates_removed`、`zero_imputation_used`、`missing_values_imputed`、`assumption_checks_present`、`zero_variance_recorded`、`effect_size_present`、`confidence_interval_present`、`primary_result_present`、`p_value_primary_matches_primary_result`、`p_value_top_matches_headline`、`top_level_test_matches_headline`、`legacy_result_complete`、`legacy_result_present`、`headline_mode`、`no_silent_correlation_fallback`、`analysis_status`、`contract_status`、`primary_track_present`、`legacy_track_present`、`p_zero_preserved`、`alpha_used`、`multiple_comparison_correction`、`global_holm_present`、`deterministic_design`、`primary_conclusion_visible` |
| `run_manifest` | `command`、`argv`、`seed`、`python`、`versions`、`started_utc`、`rounding`、`determinism` |
| `artifacts` | 各产物相对路径（含 `audit_report`） |
| 顶层 legacy 兼容口径 | `n`、`mean`、`sd`、`median`、`p_value`、`effect_size`、`effect_size_name`、`ci_lower`、`ci_upper`、`test`、`conclusion`、`headline_mode`、`legacy_result`、`conclusion_legacy`、`p_value_legacy`、`effect_size_legacy`、`effect_size_legacy_name`、`ci_lower_legacy`、`ci_upper_legacy`、`test_legacy` —— 顶层七个字段来自**同一个** legacy 检验（v1 选择顺序）；无 legacy 对应项（如配对）时顶层取主检验并标 `headline_mode=primary` |
| 主检验规范轨 | `primary_result`、`p_value_primary`、`effect_size_primary`、`effect_name_primary`、`test_primary`、`conclusion_primary` —— 与统计上选中的主检验一致；报告正文使用这一轨 |
| 状态 | `status`（= `analysis_status`，`complete/partial/failed`）、`contract_status`（`complete/partial/unknown`）、`delivery_status`（`complete/partial/failed`）；`results_by_test` 收录主检验中实际计算成功的检验节点 |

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
  `required`、`"required":[...]` 片段；`case.json` 的 `output_contract` / `required`；
  **独立的 `output_contract*` 文件**（自动发现 /input、case 目录、/app/work、cwd；也可 `--contract-file` 显式指定）；
  命令行 `--contract-fields`。JSON Schema 的 `properties` **只记为可选**（`optional_fields`），
  不会当必填；`case.json` 的 `properties` 同理记入 `contract_optional_fields`。
- 逐个检查：顶层存在（`location=top_level`, `match=exact`）→ 嵌套存在（nested）→
  语义别名（alias，如 `effect_name`→`effect_size_name`、`sample_size`→`n`，记入 `mapped`）→
  归一化名称（normalized）→ 都没有才进 `missing`/`unmapped`；数值型字段做类型检查（`type_issues`）。
- 契约缺失只影响 `contract_status=partial`，写入 `limitations` 与 `human_confirmation`，
  **不改变 `analysis_status`/`status`**，**绝不伪造数值**；
- 语义别名命中后，会把**原始 required 字段名**连同匹配到的值写入 result.json 顶层；
  `contract.emitted_from_alias` 记录这些字段（`effect_name` 这类原始契约名不会被漏掉）；
- 若找到多个候选 `output_contract*` 文件，按固定优先级（case/task 目录 → /input → /app/work →
  当前目录）使用第一个，并在 `limitations` 与 `human_confirmation` 报告冲突；其余候选记录在
  `sources.contract_document.candidate_files`，**不静默合并**；
- 没有任何契约字段可解析时 `contract_status=unknown`、`parse_status=no_machine_readable_contract`，
  仍保留完整证据；`delivery_status` 不因契约未知自动降级；
- 顶层 legacy 口径的 `test/p_value/effect_size/CI/conclusion` 必须来自同一个 legacy 检验
  （`legacy_result`）；主检验规范口径在 `primary_result`/`*_primary`，两种口径不混读。
  主检验不可计算时不会用 Pearson 替代；只有完全没有组间/配对分析时，Pearson 才会出现在
  legacy/顶层口径（`headline_mode=correlation`）。
