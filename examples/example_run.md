# 最小调用示例（示例数据，非正式案例）

> 本文件中的全部数字来自**合成示例数据** `examples/example_input.csv`，
> 用于说明接口与输出形态，**不是**任何正式案例的结果，也不冒充正式结果。

## 运行

```bash
python scripts/analyze.py \
  --input examples/example_input.csv \
  --group group --target value \
  --out /app/output/example_out --seed 20260101
```

可选：`--case-json examples/example_case.json` 让脚本自动发现数据文件与输出契约字段。

## 输入

| 项目 | 值 |
|-|-|
| 文件 | `examples/example_input.csv`（3 组 × 12 行，故意含缺失、重复与异常值） |
| 分组变量 | `group`（control / treatment / placebo） |
| 结局变量 | `value`（未标注单位，用于演示“单位不明列入待确认”） |
| 协变量 | `weight` |

## 清洗（脚本自动记录，见 `cleaning_log.json`）

| 步骤 | 结果 |
|-|-|
| 完全重复行 | 删除 4 行（36 → 32） |
| 缺失值 | `NA` 与 `?` 各 1 个；按 `value, group` 整行剔除 2 行（32 → 30），**未插补** |
| 类型转换 | `value` 从字符串转数值（含 `NA`/`?` 标记），失败 0 |
| 异常值 | IQR+MAD 双规则标记 2 个值（control 15.8、treatment 17.2），**保留原值**，另给剔除版敏感性结果 |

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

## 主结果

| 指标 | 值 |
|-|-|
| 主检验（自动选择） | Kruskal-Wallis（正态性被拒绝）+ 两两 Mann-Whitney（Holm 校正） |
| Kruskal-Wallis | H = 18.24，df = 2，p = 1.09e-04 |
| 对照参数检验 | one-way ANOVA F = 7.11，p = 0.00331 |
| 效应量 η² | 0.3449，95% CI [0.1753, 0.9199]（bootstrap 2000 次，seed 20260101） |
| ω² / ε² | 0.2893 / 0.6016 |
| 事后（MW + Holm） | control–treatment 0.00605；control–placebo 0.01564；treatment–placebo 0.00037 |

一句话结论（`result.json > conclusion`）：

> 组间差异在 α=0.05 下具有统计学意义：F 检验 p = 0.0033132，η² = 0.344889，
> 95% CI [0.175285, 0.919911]（组别可解释的方差比例）；事后两两比较中经校正仍显著的对：
> [control–treatment, control–placebo, treatment–placebo]。统计显著不等于实际重要，
> 需结合效应量区间与学科阈值判断。

## 图（`figures/`）

- `boxplot_value_by_group.png` — 箱线图 + 原始点（每组 n 标注）
- `qq_value.png` — 分组 Q-Q 图
- `hist_value.png` — 直方图

## 基线对照（同一数据、同一问题，见 `scripts/baseline_compare.py`）

| 做法 | 结果 |
|-|-|
| 基线：3 次未校正两两 t 检验 | control–treatment p=0.00589；control–placebo p=0.746；treatment–placebo p=0.00068；无清洗记录、无假设检验、无效能量/区间 |
| 本 Skill | Kruskal-Wallis p=1.09e-04；η²=0.3449 [0.1753, 0.9199]；MW+Holm 三个对均显著；清洗/假设/区间/限制全部留痕 |

> 注意：基线未校正、未检验假设，因此它的 p 值与“显著”判断与 Skill 不一致是**预期结果**；
> 该对照用于演示证据覆盖面的差异，不用于宣称某个具体数字“正确”。

## 复现

```bash
# 幂等性：两次运行 result.json 除时间戳外逐字节一致（selftest 已验证）
python scripts/selftest.py
```
