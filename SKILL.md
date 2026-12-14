---
name: rigorous-case-stats
description: Run one statistical case end to end from /input/case.json — clean duplicates, missing values and outliers with logged counts, test distributional assumptions, choose the matching test for the design, attach an effect size and 95% confidence interval, and write a reproducible /app/output/result.json plus tables, figures, code and logs. Use when a case asks for descriptive statistics, group comparisons, correlations, hypothesis tests or interpretation of scientific tabular or SQLite data.
---

# 科研统计分析（可复核证据版）

本 Skill 把一份“脏”的科研表格或数据库，按可复核的流程做成能写进报告的结果：
先清洗并记录每一处改动，再检验假设、选对方法、给效应量与置信区间，最后给出
区分“统计显著”和“实际意义”的解释。**所有数字都能由保存的脚本、输入快照和
随机种子复算出来。**

## 何时使用

- 案例要求：描述统计、两组/多组比较、相关分析、方差分析、卡方检验、配对比较；
- 数据是 CSV / TSV / Excel / JSON / SQLite，含缺失值、异常值、重复记录、单位或类型不规范；
- 需要交付 `result.json`、清洗表、统计表、图、代码与运行日志。

不适用：实验设计、样本量估算、meta 分析、时间序列建模、机器学习预测。
遇到这些情况按“限制”记录，不要硬做。

## 快速开始（60 秒）

本 Skill 安装后位于 `/skills/weekly-skill`（脚本入口 `scripts/analyze.py`）。
下面几条命令等价，按运行环境选一条：

```bash
# A. 在技能目录内运行（推荐）
cd /skills/weekly-skill && python scripts/analyze.py \
  --case-json /input/case.json --task-md /input/task.md \
  --out /app/output --seed 20260101

# B. 用绝对路径运行（不切换目录）
python /skills/weekly-skill/scripts/analyze.py \
  --case-json /input/case.json --task-md /input/task.md \
  --out /app/output --seed 20260101

# C. 指定数据与变量（case.json 结构未知时最稳；变量名按 task.md 的问题选择）
python /skills/weekly-skill/scripts/analyze.py --input /input/data.csv \
  --group group_col --target y_col --out /app/output --seed 20260101

# D. SQLite：自动枚举表；也可显式给查询
python /skills/weekly-skill/scripts/analyze.py --input /input/data.db \
  --sql "SELECT * FROM lab" --out /app/output --seed 20260101

# E. 任务要求比较但数据没有分组列时（如只有数值特征与数值结局）：
#    显式声明按结局中位数/三分位构造分组，结果里会写明这是分析者构造的分组
python /skills/weekly-skill/scripts/analyze.py --input /input/data.csv \
  --target y_col --auto-split median --out /app/output --seed 20260101
```

运行后检查 `--out` 目录：`result.json` 是主交付物，其余文件是证据。
中间文件写在 `/app/work`，最终产物只写 `/app/output`。

## 输入

| 来源 | 说明 |
|-|-|
| `/input/case.json` | 案例元数据。脚本递归扫描其中的路径字符串，自动识别 `.csv/.tsv/.xlsx/.json/.db/.sqlite` 数据源；也读取字段字典（`dictionary/fields/units/columns`）与 `output_contract` 字段 |
| `/input/task.md` 或案例正文 | 任务要求。脚本解析其中“输出契约 / output_contract / 必须字段”等段落，把要求的字段名记入 `contract.required_fields` 并逐项核验 |
| 其它材料 | 论文片段、数据字典、SQL 说明；`sources` 中记录每个文件的 sha256 与行数 |

路径规则：相对路径先按 `/input` 解析，再按 `case.json` 所在目录解析，最后按工作目录解析。
数据源缺失时不会伪造数据，而是 `status=failed` 并在 `limitations` 写明缺什么。

## 输出（`--out` 目录）

| 文件 | 内容 |
|-|-|
| `result.json` | 主交付物：`case_id`、`status`、清洗记录、描述统计、假设检验、推断结果、效应量与区间、图、不确定性、限制、来源、变更记录、运行清单、契约核验 |
| `cleaned_data.csv` | 清洗后的分析表（稳定排序，保留异常值标记） |
| `descriptive.csv` / `inference.csv` | 便于复核的整洁表格 |
| `cleaning_log.json` | 每条清洗规则与受影响行/列计数，可据此复原 |
| `run_meta.json` | 输入哈希、随机种子、Python/依赖版本、运行耗时、舍入规则 |
| `report.md` | 人读报告：数据→清洗→假设→方法→结果→解释→限制 |
| `figures/*.png` + `figures/index.json` | 图、图注、生成代码与 sha256（matplotlib 不可用时记录 `skipped`） |
| `logs/run.log` | 运行日志（命令、警告、异常） |

`result.json` 顶层固定包含 `case_id` 与 `status`（`complete`/`partial`/`failed`），
并同时给出常用字段别名（`n`、`mean`、`sd`、`p_value`、`effect_size`、`ci_lower`、
`ci_upper`、`test`、`conclusion`），便于不同输出契约直接取用。

## 工作流程（按顺序做，不要跳步）

1. **读字典与约束**：读 `case.json` 的字段含义、单位、取值约束，记入 `sources`。
   单位不明（如 μg 还是 mg、% 还是比例）时写入 `uncertainty.units_ambiguous` 与
   `human_confirmation`，**不要默认按某一个单位硬算**。
2. **载入**：识别分隔符/编码/表结构；SQLite 用只读连接，记录 SQL 与耗时。
3. **清洗**（`scripts/lib/clean.py`，规则见 `references/data_rules.md`）：
   - 完全重复行去重；计数写入 `cleaning.duplicates`；
   - 缺失值识别 `NA/NaN/NULL/?/-/空` 等标记；默认**整行剔除**（listwise），
     逐列统计缺失数并在报告中写明删了多少行、哪些列受影响；**绝不把缺失当 0**；
   - 字符串型数值列（含单位、千分位、百分号、Unicode 负号）尝试转换，失败计数入日志；
   - 异常值用 IQR（1.5×）与 MAD 稳健 z（|z|>3.5）双规则标记；**保留原值**，同时给出
     剔除版与保留版的敏感性结果；任何剔除都要有规则名与计数。
4. **描述统计**：n、缺失、均值、SD（ddof=1）、中位数、Q1/Q3、IQR、最小/最大、
   变异系数、偏度、峰度；分类变量给频数与占比；每个统计量标注单位与口径。
5. **假设检验**（`references/test_selection.md`）：
   - 正态性：Shapiro-Wilk（3≤n≤5000，分组做；n>5000 改用偏度/峰度与 QQ 图判断）；
   - 方差齐性：Levene（中心化默认 median，稳健）；
   - 样本量 <3 或组内方差为 0：不套参数检验，记录限制。
6. **推断与方法选择**：按设计（独立/配对、2 组/多组、连续/分类）自动选方法；
   假设不满足时降级到稳健方法（Welch / Mann-Whitney / Kruskal-Wallis）并同时报告
   参数与非参数结果，**不反复换方法直到显著**；多重比较用 Holm（默认）或 BH，
   报告校正前后 p 值。
7. **效应量与区间**（`references/effect_size_ci.md`）：Hedges' g、均值差区间、
   η²/ω²、rank-biserial、Cramér's V、Fisher-z 相关区间；方向、口径、置信水平写清楚。
   区间解释为“参数估计的不确定性”，**不是个体取值范围**。
8. **图**（`references/figures.md`）：直方图+箱线图、QQ 图、散点/相关热图；
   标注坐标轴单位与样本量；不美化、不裁切坐标轴误导差异。
9. **解释**（`references/interpretation.md`）：把结论翻译成科研表述，区分
   统计显著与实际意义，给“能写到报告里的句子 + 不能说的句子”，列出不适用条件、
   剩余不确定性与需要人工确认的环节。
10. **组装与自检**：`scripts/lib/result.py` 写 `result.json`，核验契约字段，
    运行 `python scripts/selftest.py`（合成数据、7 类情形、确定性）确认脚本可用。

## 硬性规则

- 缺失值不得按 0 参与计算；不得整行删除却不记录删了多少。
- 重复记录必须去重并计数；不得让样本量凭空变大。
- 三组及以上不得套两样本 t 检验；假设未检验不得直接套参数方法。
- 只报 p 值不合格：关键结论必须带效应量与 95% 区间。
- `p<0.05` 只能写“有统计学差异”，不能写“证明有效/证明更大”。
- 多重比较必须校正，不得为凑显著反复换检验。
- 数据自带的分组变量优先；只有任务明确要求比较而数据没有分组变量时，才可用
  `--auto-split` 构造分组，且必须在 `limitations` 写明“分组为分析者构造”。
- 任何无法计算、无法解释、单位不明、结果异常的情况：写入 `limitations`、
  `uncertainty` 或 `human_confirmation`，`status` 至少为 `partial`，**不得静默忽略**。
- 不虚构数据、不预置答案、不把示例结果冒充正式案例结果。

## 失败与降级

| 情况 | 行为 |
|-|-|
| 找不到数据文件 | `status=failed`，`limitations` 写明搜索过的位置 |
| 全列缺失 / 清洗后样本量过小 | `status=partial`，描述统计可用则给，推断标 `not_computable` 与原因 |
| 组内方差为 0 | 跳过该检验并记录 `zero_variance`，改用其它可解释的量 |
| 非数值列被要求当数值用 | 记录 `coercion_failures`，不强行转换 |
| SQLite 表不存在/查询失败 | 记录 SQL、错误原文与表清单，`status=partial` |
| scipy 不可用 | 描述统计照常输出，推断标 `not_computable` 并写明缺依赖 |
| matplotlib 不可用 | 图记为 `skipped`，其余结果不受影响 |
| 样本量不足（如 n<3） | 不做推断，只给描述统计与限制说明 |

## 参考文件

- `references/data_rules.md` — 缺失、重复、异常值、类型与单位的判定规则
- `references/test_selection.md` — 按分布与设计选检验的决策树与阈值
- `references/effect_size_ci.md` — 效应量定义、方向、区间公式与解释
- `references/figures.md` — 图表选择与规范
- `references/interpretation.md` — 结果解释模板与“不能说的句子”
- `references/sqlite_rules.md` — 数据库字段语义、查询与失败处理
- `references/output_schema.md` — `result.json` 字段表与契约核验
- `references/reproducibility.md` — 种子、版本、确定性、舍入与复算步骤
- `references/comparison_protocol.md` — 基础 Agent 与加载 Skill 的公平对照协议
- `references/exceptions.md` — 异常情形清单与人工确认点

## 最小示例

`examples/` 给出一个合成案例（3 组、含缺失/重复/异常值），
运行 `python scripts/analyze.py --input examples/example_input.csv --group group --target value --out /tmp/example_out --seed 20260101`
即可复现，示例输出与命令见 `examples/example_run.md`，明确标注为**示例**。
