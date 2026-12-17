# 最小调用示例（示例数据，非正式案例）

> 本节数字全部来自**合成示例** `examples/example_input.csv`，用于说明接口与输出形态，
> **不是**任何正式案例的结果，也不冒充正式结果。版本：v4（2026-12-17）。
> v4 的统计数值不因口径调整改变：主检验仍是 Kruskal-Wallis；顶层 `p_value/effect_size/
> test/conclusion` 改为**同一 legacy 检验**（本示例为 one-way ANOVA）的完整兼容口径，
> 统计主检验在 `primary_result` / `conclusion_primary` / `*_primary`；两套不混读。

## 运行

```bash
python scripts/analyze.py \
  --input examples/example_input.csv \
  --group group --target value \
  --out /app/output/example_out --seed 20260101
```

可选：`--case-json examples/example_case.json` 让脚本自动发现数据文件与输出契约字段；
不传任何参数时脚本会自动找 `/input/case.json`、`/input/task.md`、数据文件。

## 输入

| 项目 | 值 |
|-|-|
| 文件 | `examples/example_input.csv`（3 组 × 12 行，故意含缺失、重复与异常值） |
| 分组变量 | `group`（control / treatment / placebo） |
| 结局变量 | `value`（未标注单位，用于演示“单位不明列入待确认”） |
| 协变量 | `weight` |

## 清洗（`cleaning_log.json`）

| 步骤 | 结果 |
|-|-|
| 完全重复行 | 删除 4 行（36 → 32）；另给“保留重复”的敏感性对照 |
| 缺失值 | `NA` 与 `?` 各 1 个；按 `value, group` 整行剔除 2 行（32 → 30），**未插补** |
| 类型转换 | `value` 从字符串转数值（含 `NA`/`?` 标记），失败 0；无百分号换算 |
| 异常值 | IQR+MAD 双规则共识标记 2 个值（control 15.8、treatment 17.2），**保留原值**，另给剔除版敏感性结果 |

## 描述统计（节选）

| 变量 | n | 均值 | SD | 中位数 |
|-|-|-|-|-|
| value | 30 | 13.0433 | 1.153 | 12.65 |
| weight | 32 | 50.1406 | 0.3089 | 50.15 |

## 假设检验

| 检查 | 结果 |
|-|-|
| Shapiro-Wilk（control） | p = 1.90e-05，拒绝正态 |
| Shapiro-Wilk（treatment） | p = 8.24e-06，拒绝正态 |
| Shapiro-Wilk（placebo） | p = 0.983，不拒绝正态 |
| Levene（center=median） | p = 0.585，方差齐 |

## 主结果（`primary_result` 主检验规范轨）

| 指标 | 值 |
|-|-|
| 主检验（自动选择） | Kruskal-Wallis（正态性被拒绝）+ 两两 Mann-Whitney（Holm） |
| Kruskal-Wallis | **H = 18.2434，df = 2，p = 1.0927e-04** |
| 主效应量 ε²（绑定主检验） | **0.601609，95% CI [0.286122, 0.882741]**（bootstrap 2000 次，seed 20260101） |
| 对照参数结果 | one-way ANOVA F = 7.107，p = 0.00331；η² = 0.3449 [0.1753, 0.9199]；ω² = 0.2893 |
| 事后（MW + Holm） | control–treatment 0.00605；control–placebo 0.01564；treatment–placebo 0.000367 |
| 全局 Holm | 本案例全局族 3 个检验（2 个组间比较 + 1 个相关），见 `inference.global_holm` |
| 图 | 3 张：箱线图+点、QQ、直方图（组间比较不再机械加相关性散点） |

主检验一句话结论（`result.json > conclusion_primary`；报告正文使用这一口径）：

> 在 α=0.05 下具有统计学意义：H = 18.2434，p = 0.000109267，epsilon squared = 0.601609，
> 95% CI [0.286122, 0.882741]（Kruskal-Wallis 检验的是多组秩分布差异）；事后两两比较（Holm）
> 仍显著的对：[control–treatment, control–placebo, treatment–placebo]。
> 统计显著不等于实际重要，需结合效应量区间与学科阈值判断。

### 顶层 legacy 兼容口径（`result.json > legacy_result`，用于与旧字段读取方对照）

| 项目 | 值 |
|-|-|
| 检验 | one-way ANOVA（normal in all groups, equal variances）+ Tukey HSD |
| p | 0.0033132（ANOVA p；不是主检验 Kruskal 的 p） |
| 效应量 | eta squared = 0.344889，95% CI [0.175285, 0.919911] |
| 一句话结论 | `result.json > conclusion`（由同一 legacy 检验生成） |

> v4 的顶层 `test` 与 `p_value` 都来自同一 legacy 检验（不再出现“test 写 Kruskal/ Welch、
> p 取 ANOVA”的混搭）；主检验规范记录在 `primary_result`。官方 output_contract / 白板不可见时，
> 两套口径都完整保留，标签清楚（`headline_mode=legacy_compat`）。

## 基线对照（同一数据、同一问题；3 次重复）

`python scripts/baseline_compare.py --input examples/example_input.csv --group group --target value --out /tmp/compare --repeats 3`

| 做法 | 结果 |
|-|-|
| 基线：3 次未校正两两 t 检验 | min p = 0.000679（control–placebo 0.746，其余见 comparison.md）；无清洗记录、无假设检验、无效应量/区间 |
| 本 Skill | Kruskal-Wallis p = 1.09e-04；ε² = 0.6016 [0.2861, 0.8827]；MW+Holm 三个对均显著；清洗/假设/区间/限制全部留痕 |
| 检查表 | 基线 0/10，Skill **10/10** |
| 重复 | 3 次 Skill 结果稳定哈希完全一致；耗时各约 10–11 s |

> 注意：基线未校正、未检验假设，因此它的 p 值与“显著”判断与 Skill 不同是**预期结果**；
> 该对照用于演示证据覆盖面的差异，不用于宣称某个具体数字“正确”。

## 复现

```bash
python scripts/selftest.py                 # 58/58
python scripts/analyze.py ... --seed 20260101   # 两次运行除时间戳外逐字节一致
```
