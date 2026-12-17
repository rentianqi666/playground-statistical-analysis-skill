---
name: rigorous-case-stats
description: Run one statistical case end to end from /input/case.json and task.md — clean duplicates, missing values, outliers and dictionary-declared missing codes with logged counts, test distributional assumptions, choose the matching test for the design (independent groups, paired, multi-group), attach an effect size and 95% confidence interval, discover the standalone output_contract document, emit all original required contract fields, and write a reproducible /app/output/result.json with a complete legacy-compatible headline plus a canonical primary_result/legacy_result, contract checks and honest status. Use when a case asks for descriptive statistics, group comparisons, paired comparisons, correlations, hypothesis tests or scientific-data interpretation.
---

# 科研统计分析（可复核证据版）

把一份“脏”的科研表格或数据库做成能写进报告的结果：清洗并记录每一处改动 →
检验假设 → 按设计和分布选对检验 → 给与主检验一致的效应量与 95% 置信区间 →
写 `result.json`。**所有数字都能由脚本、输入哈希与随机种子复算。**

## 运行卡（先读这一段）

**执行顺序：显式参数 > case.json/task.md 中明确写出的参数 > 数据驱动推断**；每一级都写入
`analysis.parameter_sources`。显式参数与 task.md 冲突时不要静默覆盖，报告冲突。
运行前先读 `/input/case.json`、`task.md` 和 `/input` 下任何 `output_contract*` 文档。

```bash
# 首选：显式给出任务里点名的输入、分组与结局（Skill 安装在 /skills/weekly-skill）
python /skills/weekly-skill/scripts/analyze.py \
  --case-json /input/case.json --task-md /input/task.md \
  --input /input/data.csv --group <group_col> --target <target_col> \
  --out /app/output --seed 20260101

# 兜底：没有显式参数时才自动发现（结果写入 sources.input_discovery）
python /skills/weekly-skill/scripts/analyze.py --out /app/output --seed 20260101
# 自动发现：/input/case.json、/input/task.md、/input/output_contract.*（再退当前目录）；
# 数据从 case.json 声明 → /input → /app/work → 当前目录扫描；
# 找不到时 status=failed 并列出搜索位置。
# python3 缺失时用 python；脚本自行解析模块路径，不依赖 cd。
```

可选参数（按任务需要加，不要为了“多算命”乱加）：

| 参数 | 何时用 |
|-|-|
| `--input <file> [--sql "..."]` | 显式指定数据/SQLite 查询（表选择：先按 task.md 语义匹配，再退回最大表，候选写入 `data.source.table_candidates`） |
| `--group <col> --target <col>` | 任务指定了分组与结局变量 |
| `--paired --pair-col <id> --target <A> --paired-with <B>` | 同一对象两次测量（配对 t / Wilcoxon 配对符号秩） |
| `--auto-split median\|tertile` | **仅当**任务明确要求组间比较且数据没有分组列时；会生成 `__auto_split_*` 并在 limitations 写明“分析者构造分组” |
| `--alpha 0.01` | 任务给定显著性水平时（贯穿正态性/方差齐性判断、结论与显著性措辞） |
| `--missing-codes "9999,-1"` | 字段字典外的哨兵缺失码（case.json 的 `missing_values` 会自动读取） |
| `--contract-file <path>` | 显式指定 output_contract 文档（.json/.md/.txt/.yaml）；不给时自动发现 |
| `--contract-fields a,b,c` | 任务正文与契约文档都没有机器可读字段时补充必填字段 |

**完成判据**（`/app/output` 下）：`result.json`（含 `case_id` + 全部原始 output_contract
必填字段（若拿到契约）+ `primary_result`/`legacy_result`）、`descriptive.csv`/`inference.csv`/`cleaned_data.csv`、
`audit_report.json`、`report.md`、`figures/`、`logs/run.log` 齐全。

**失败处置**：读 `result.json` 的 `errors/limitations` 与 `logs/run.log`；
缺 matplotlib 时图记 `skipped`（不影响数值）；缺 scipy 时推断记 `not_computable`，
描述统计仍可用。**不要伪造缺失的数值，也不要拿别名猜值。**

## 输入

| 来源 | 说明 |
|-|-|
| `/input/case.json` | 案例元数据。递归扫描路径字符串识别数据源；读取字段字典、`output_contract`/`required` 字段、`missing_values`/`sentinel_values` 缺失码 |
| `/input/task.md` | 任务要求。契约解析支持：关键词段落（输出契约/必须字段/output_contract）、**Markdown 表格**、**```json 代码块**、**JSON Schema（required/properties）**、`"required":[...]` 片段 |
| `/input/output_contract*`（若存在） | 独立的输出契约文档：`.json` 按 JSON Schema/字段表解析，`.md/.txt/.yaml` 按表格/列表解析；`required` 为必填，`properties` 只记可选。来源写入 `sources.contract_files` |
| 其它材料 | 数据字典、SQL 说明；`sources` 记录 sha256、发现路径、契约来源计数 |

## 输出（`--out` 目录）

| 文件 | 内容 |
|-|-|
| `result.json` | 主交付物：`case_id`、`status`、`analysis_status`、`contract_status`、`delivery_status`、`primary_result`、`legacy_result`、清洗、描述、假设、推断、效应量、区间、契约、QA、限制、来源、变更、运行清单、顶层口径字段 |
| `cleaned_data.csv` | 清洗后的分析表（保留异常值标记列） |
| `descriptive.csv` / `inference.csv` | 整洁表；推断表直接从 `primary_result` 生成 |
| `cleaning_log.json` | 每条清洗规则与计数（缺失码、百分号尺度换算、重复、异常值语义） |
| `run_meta.json` | 输入哈希、seed、alpha、依赖版本、舍入规则 |
| `audit_report.json` | 机器可读审计：输入、契约、primary_result、QA、复现命令 |
| `report.md` | 人读报告（方法与主检验一致） |
| `figures/*.png` + `figures/index.json` | 箱线图+点、直方图、QQ、散点（相关/配对）、相关热图；sha256 与图注 |
| `logs/run.log` | 运行日志 |

`result.json` 固定有 `case_id`、`status`（= `analysis_status`，`complete/partial/failed`）、
`contract_status`（`complete/partial/unknown`）、`delivery_status`（`complete/partial/failed`）、
`primary_result`、`legacy_result` 与两套**完整、互不混读**的口径：

- **顶层 legacy 兼容口径**（`headline_mode="legacy_compat"` 或纯相关时为 `correlation`）：
  `p_value`、`effect_size`、`effect_size_name`、`ci_lower`、`ci_upper`、`test`、`conclusion`。
  这七个字段来自**同一个 legacy 检验**（v1 旧顺序：Welch t / Student t → one-way ANOVA →
  Kruskal-Wallis → Welch ANOVA；仅在未做任何组间/配对分析、纯相关任务时才用 Pearson）。
  `test` 与 `p_value` 必须互相匹配（不再出现“test 写 Welch ANOVA、p 用 ANOVA”的混搭）；
  `legacy_result` 保存同一口径的完整对象；
- **主检验规范轨**：`primary_result`（统计上实际选中的主检验）以及
  `p_value_primary`、`effect_size_primary`、`effect_name_primary`、`test_primary`、
  `conclusion_primary`；**科学解释与报告正文只用这一轨**；
- **legacy 轨**：`p_value_legacy`、`effect_size_legacy`、`effect_size_legacy_name`、
  `ci_lower_legacy`、`ci_upper_legacy`、`test_legacy`、`legacy_result`；
- 若主检验没有 legacy 对应项（如配对），顶层取主检验口径，`headline_mode="primary"`。
  **主检验不可计算时不会悄悄用 Pearson 相关替代**；只有纯相关任务才让相关成为顶层结果。

`contract`：`required_fields` 来自 case.json、task.md 与独立 output_contract 文档的
`required`/contract 字段/字段表；`properties` 只记 `optional_fields`，不当必填；
`mapped` 记录语义别名命中，且**命中后会把原始必填字段名真正写入 result.json 顶层**
（`contract.emitted_from_alias` 留痕，例如 `effect_name` 会被真的输出）；
无契约 -> `contract_status=unknown`（不得伪装 complete）；契约缺失只改 `contract_status`，
**不改 `analysis_status`**；`delivery_status` 综合判定。

## 工作流程（按顺序做）

1. **读字典与约束**：字段含义、单位、取值约束、缺失码。单位不明 → `uncertainty.units_ambiguous`
   + `human_confirmation`，**不硬换算**。
2. **载入**：CSV/TSV/Excel/JSON/SQLite；SQLite 只读、记录表清单与查询；
   表选择先语义匹配（表名/列名出现在 task.md 中），并列候选写入 `table_candidates`。
3. **清洗**（`scripts/lib/clean.py`，规则见 `references/data_rules.md`）：
   - 完全重复行去重并计数（另给“保留重复”的敏感性对照）；
     存在编号列时**单独报告重复编号**（可能是重复测量而非重复导入）；
   - 缺失：字典缺失码（`missing_values` 等）+ `NA/NaN/NULL/?/-/空`，**整行剔除并逐列计数**；
     绝不按 0 处理；
   - 字符串数值转换（千分位/单位/百分号/Unicode 负号），失败计数；百分号换算写进
     `coercion.percent_to_proportion` 与 `scale_changes`；
   - 异常值：IQR 1.5× 与 MAD |z|>3.5 双规则标记（单个规则命中 vs 双规则共识分别保留），
     **保留原值**，另给剔除版敏感性结果。
4. **描述统计**：n、缺失、均值、SD(ddof=1)、中位数、Q1/Q3、IQR、最小/最大、CV、偏度、峰度；
   分类变量频数与占比；标注单位与口径。数值型“类别编码”列（class/group/type…，2–12 个水平）
   记为分组候选（`group_like_numeric`），**只有 task.md 明确点名该列时才作为默认分组**
   （`group_like_used`）；显式 `--group` 永远最高优先，且该列会从默认结局列中排除；
   默认/显式运行必须收敛到同一任务语义，来源写入 `analysis.parameter_sources` 与
   `comparison.group_source`（explicit / task.md / inferred_categorical）。
5. **假设检验**（`references/test_selection.md`）：
   - 正态性：Shapiro-Wilk（3≤n≤5000）；**n>5000 用 D'Agostino K²，测不了就记 not_assessed，
     不得当“通过”**；样本量 <3 不检验；
   - 方差齐性：Levene（median）；零方差组写入 `zero_variance`（全组常数 → 不做检验）；
   - 配对设计：先验证配对键唯一与配对完整；对**差值**做正态性判断 →
     配对 t 或 Wilcoxon 符号秩（零差按 zero_method=wilcox 处理）。
6. **选方法与主检验**：2 组独立：Student（正态+方差齐）/ Welch（正态+方差不齐，或非正态但
   每组 n≥30）/ Mann-Whitney（非正态且小样本）；多组：ANOVA+Tukey / Welch ANOVA+两两 Welch /
   Kruskal-Wallis+两两 MW（各带族内 Holm）；分类：卡方（2×2 Yates），
   **2×2 期望频数<5 时 Fisher 精确 p 作为主 p**；相关/关联族内 Holm。
   **Mann-Whitney / Kruskal 只解释为分布或秩差异**，分布在形状相近时才可谨慎谈中位数差异。
7. **效应量与区间**：与主检验绑定——t 检验用 Hedges' g（CI 不再重复乘 J）、
   Mann-Whitney/Wilcoxon 用 rank-biserial、ANOVA/Welch ANOVA 用 η²（bootstrap CI）、
   Kruskal-Wallis 用 ε²（bootstrap CI）、配对 t 用 Cohen's d_z；方向与口径写在条目里。
8. **多重比较**：族内 Holm（事后/相关/关联）+ **全案例全局 Holm**（所有主检验 + 相关 +
   分类关联一个族，`p_global_holm` 写入每条推断），校正前后都保留。
9. **图**（`references/figures.md`）：组间比较只画箱线图+点、QQ、直方图、相关热图；
   **不再机械添加相关性散点**；纯相关任务保留散点，配对任务保留配对散点；每张图记录
   `purpose` 与 `selection_reason`；标单位与 n，不裁切坐标轴；matplotlib 缺失记 skipped。
10. **解释**（`references/interpretation.md`）：区分统计显著/实际意义，给可写与不可写的句子，
    列不适用条件、剩余不确定性与人工确认点；报告正文与 `conclusion_primary` 由 `primary_result` 生成；
    顶层 `conclusion` 是 legacy 兼容口径，两套不要混读。
11. **组装与自检**：写 `result.json`、`audit_report.json`，跑
    `python scripts/selftest.py`（58 项：7 类情形 + 双轨完整口径 + p=0 + 配对 + alpha +
    契约 Schema/别名/properties 可选/必填字段落地/独立契约文档 + 状态拆分/unknown +
    零方差 + 重复编号 + SQLite 失败 + 默认发现 + 数值类别按任务名分组 + 默认/显式等价 +
    无静默相关回退 + 图选择 + 确定性）。

## 硬性规则

- 缺失不得按 0；整行剔除必须报数；重复行去重必须计数；重复编号单独报告。
- 三组及以上不得套两样本 t；假设未检验不得套参数方法；零方差必须记录。
- 每个结论必须绑定**与主检验一致**的效应量与 95% CI；`p<0.05` 不等于“证明有效”。
- 配对数据必须用配对方法；无法配对就报错（partial + 原因），**不得静默按独立样本处理**。
- 主检验不可计算时顶层 p 值保持空，**不得死回退到 Pearson 相关**顶替组间/配对的结论。
- 顶层 legacy 口径的 `test/p_value/effect_size/CI/conclusion` 必须来自同一个 legacy 检验；
  `primary_result`（及 `*_primary`）是统计上选中的主检验——两轨都完整、都清楚标注，**不得混用**。
- 拿到 output_contract 时，**原始 required 字段名必须真的出现在 result.json 顶层**；
  只做别名映射不算满足。拿不到契约时 `contract_status=unknown`，不得伪装 complete。
- 组间比较不得机械添加相关性散点；每张图必须有 purpose/selection_reason；默认/显式运行应等价。
- 多重比较必须校正（族内 + 全局）；不得为凑显著反复换检验。
- 无法计算/无法解释/单位不明/结果异常：写 `limitations` / `uncertainty` /
  `human_confirmation`，`status` 至少 `partial`，**不得静默忽略**。
- 不虚构数据、不预置答案、不把示例结果冒充正式案例结果。

## 失败与降级

| 情况 | 行为 |
|-|-|
| 找不到数据文件 | `status=failed`，列出搜索位置 |
| 全列缺失 / 样本量过小 | `status=partial`，描述统计可用则给，推断 `not_computable` |
| 组内方差为 0 | 记录 `zero_variance`；全组常数 → `not_computable` |
| 非数值列被要求当数值用 | 记录 `coercion_failures`，不强行转换 |
| SQLite 查询/读取失败 | `status=partial`，列出可见表与列、SQL、错误原文（不伪造数据） |
| `--paired` 参数不全 | 拒绝配对（`limitations` 写明），p 值保持空，**不会退回独立样本或相关性** |
| scipy 不可用 | 描述统计照常，推断 `not_computable` 并写明 |
| matplotlib 不可用 | 图记 `skipped`，数值不受影响 |
| 契约字段无法匹配 | 先按语义别名匹配并落地原始字段（`contract.emitted_from_alias`）；仍缺失则 `contract_status=partial` + `limitations`，不伪造；`analysis_status` 不变；无契约 → `contract_status=unknown` |

## 参考文件

- `references/data_rules.md` — 缺失/重复/异常值/类型/单位/缺失码/重复编号
- `references/test_selection.md` — 设计与分布驱动的选法、配对、Fisher 主 p、全局 Holm
- `references/effect_size_ci.md` — 效应量定义、方向、区间公式（含主检验绑定）
- `references/figures.md` — 图表选择与规范
- `references/interpretation.md` — 解释模板与“不能说的句子”
- `references/sqlite_rules.md` — 数据库字段语义、表选择、失败处理
- `references/output_schema.md` — `result.json` 字段表与契约核验
- `references/reproducibility.md` — 种子/版本/确定性/复算
- `references/comparison_protocol.md` — 基线 vs Skill 对照协议（3 次重复、差异归因）
- `references/exceptions.md` — 异常情形与人工确认点
- `references/decision_log.md` — 关键方法决策与理由
- `references/v4_evidence.md` — v4 回归定位、自检/对照证据与提交前验收账本
- `references/result_schema.json` — 结果文件的最小 JSON Schema 示例
- `TEST_MATRIX.md` — 本地测试矩阵（夹具 → 期望行为 → 命令 → 结果）

## 最小示例

`examples/` 是一个 3 组合成案例（含缺失/重复/异常值）。
`python scripts/analyze.py --input examples/example_input.csv --group group --target value --out /tmp/example_out --seed 20260101`
可复现；示例数字与对照结果见 `examples/example_run.md`（明确标注“示例”）。
