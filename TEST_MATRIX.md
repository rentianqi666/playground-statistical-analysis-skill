# TEST_MATRIX — 本地测试矩阵

运行：`python scripts/selftest.py`（43 项，全部为合成/脱敏数据，不接触正式案例）
与 `python scripts/baseline_compare.py ... --repeats 3`。
最近一次结果：**43/43 通过**（2026-12-16，Python 3.12 / numpy 2.3 / pandas 3.0 / scipy 1.18）。

| 类别 | 夹具/场景 | 期望行为 | 对应检查 |
|-|-|-|-|
| 两组 | 12+12 正常数据 | Student t 为主，p 与效应量（Hedges g）一致 | two-group comparison produces p value / carries effect size + CI |
| 多组 | 3×10 组 | one-way ANOVA 为主 + Tukey（不使用两样本 t） | three-group uses ANOVA / post-hoc |
| 清洗 | 3 组 + 缺失 + 2 行重复 + 异常值 | 重复 2、缺失 1、异常值规则记录、limitations 非空 | duplicates counted / missing counted / outlier rule / limitations |
| 零方差 | A 全为常数、B 变化 | 不崩；`zero_variance.groups=['A']` | zero-variance does not crash / zero variance recorded |
| 小样本 | 3 行 | `status=partial` | tiny sample is partial or failed |
| 全缺失列 | 一列全空 | `status=partial` + limitations，不编造 | all-missing reported, not fabricated |
| 分类关联 | 2×2 大样本 | 卡方/Fisher 运行并给出 Cramér's V | categorical association runs |
| 确定性 | 同输入两次运行 | result.json 去掉时间戳后逐字节一致 | two runs byte-identical |
| 契约（段落） | task.md 关键词段 | 字段解析并在 result.json 中命中 | task.md contract parsed / present |
| 契约（Schema） | ```json + required/properties | 字段解析（case_id/p_value/effect_size） | JSON-Schema contract parsed |
| 主检验一致性 | MW 主（小样本非正态） | `p_value == mann_whitney.p`，效应量 rank-biserial | Mann-Whitney primary p / effect |
| 主检验一致性 | Student 主 | `p_value == ttest_student.p` | Student primary p |
| 主检验一致性 | Welch 主（n≥30 非正态） | `p_value == ttest_welch.p` | Welch primary p |
| 数值边界 | `first_not_none(0.0, 0.5)` | 返回 0.0；`primary_result` 保留 p=0.0 | first_not_none keeps 0.0 / primary_result keeps p=0.0 |
| 配对 | 16 对配对数据 | `design=paired comparison`，配对 t / Wilcoxon，差异摘要与效应量 | paired design runs / carries effect |
| 配对拒绝 | 只给 `--paired` | p 为空 + “配对分析未执行” + 不退回独立/相关 | paired without pair args refused |
| alpha | `--alpha 0.01` | analysis.alpha=0.01；结论措辞含 α=0.01 且判断一致 | alpha propagates |
| 缺失码 | case.json `missing_values:[9999]` | 9999 → NA 并计数 | missing_values codes applied |
| 重复编号 | id 列一编号两行 | `cleaning.duplicates.duplicate_ids.id` 非空 | duplicate identifiers reported |
| 数值类别 | `class` 0/1/2 + 数值特征 | `variable_types.group_like_numeric=['class']` 且产生比较 | numeric-coded class treated as grouping |
| Fisher 主 p | 2×2 期望 2.5 | `primary_test`=Fisher exact，`primary_p`=Fisher p | 2x2 expected<5 makes Fisher primary |
| 默认发现 | cwd 下 case.json/task.md/data.csv | 零参数运行即可找到三者并解析契约 | zero-argument run finds inputs |
| SQLite 失败 | 查询不存在的表 | `status=partial` + 展示可见表 `lab` | SQLite failure -> partial + tables |
| 契约别名 | task.md 要求 `effect_name` | 映射到 `effect_size_name`，`contract.mapped` 记录，不判 missing | contract alias: effect_name maps |
| Schema 可选 | `properties` 含 4 字段、`required` 仅 2 个 | 必填只有 required；`effect_size/optional_note` 入 `optional_fields` | properties are optional |
| 状态拆分 | 契约要求一个不存在的字段 | `analysis_status=complete`、`contract_status=partial` | status separation |
| 数值类别默认 | task.md 点名 `class_id`，零参数 | `group_like_used=['class_id']`，默认做主检验（按 class 分组） | numeric class default |
| 无静默回退 | 每组常数（全组零方差）但相关可算 | 顶层 `test/p_value` 为空；`p_value_legacy` 仍可对照 | no silent Pearson fallback |
| 双轨字段 | MW 主检验 | `p_value==p_value_primary`；`p_value_legacy==Welch p` | dual track |
| 对照 | 合成 3 组示例 | 基线 0/10、Skill 10/10；3 次结果哈希一致 | `baseline_compare.py --repeats 3` |

## 手动/补充验证

| 检查 | 命令 | 结果 |
|-|-|-|
| 示例运行 | `python scripts/analyze.py --input examples/example_input.csv --group group --target value --out /tmp/ex --seed 20260101` | complete；主检验 Kruskal-Wallis H=18.24 p=1.09e-4；ε²=0.6016 [0.286,0.883] |
| 包合规 | `python scripts/check_package.py --dir .` | 0 错误（文本 only、体积、frontmatter、凭证扫描） |
| 3 次重复 | `python scripts/baseline_compare.py ... --repeats 3` | 三次稳定哈希一致，耗时 ~10–11 s/次 |
