# 检验方法选择决策树（与 `scripts/lib/stats_core.py` 一致）

先看数据能不能检验，再看设计选什么。**主检验选定一次，参数与非参数结果并列报告，
不因结果不显著换方法。** `--alpha`（默认 0.05）贯穿所有判断、结论与措辞。

## 0. 前置条件与状态

| 条件 | 行为 |
|-|-|
| 每组 n ≥ 2（正态性检验 n ≥ 3） | 不足时 `not_testable`，不补造 |
| 组内方差 = 0 | 写入 `zero_variance.groups`；**所有组都常数** → `not_computable` |
| n > 5000 | 正态性改用 D'Agostino K²；仍测不了 → `not_assessed`，**按“非正态”参与选法**，不得默认通过 |
| `--alpha` | 正态性/方差齐性判断、显著性结论、事后筛选统一使用该 α |

## 1. 两组独立样本

```
Shapiro-Wilk（每组，3≤n≤5000；n>5000 用 D'Agostino K²）
  ├─ 两组都正态
  │    └─ Levene（center=median）
  │         ├─ 方差齐 → Student t（主），并列 Welch 与 Mann-Whitney
  │         └─ 方差不齐 → Welch t（主），并列 Student 与 Mann-Whitney
  └─ 至少一组非正态（含 not_assessed）
       ├─ 两组 n≥30 → Welch t（主，CLT 近似；同时报 Mann-Whitney 供复核）
       └─ 存在 n<30 → Mann-Whitney U（主），并列 t 检验
```

**估计目标必须写清**：
- Student / Welch：均值差（`estimand = difference in means`）；
- Mann-Whitney：秩分布差异（随机优势），**只有两分布形状相近时才可谨慎解释为中位数差异**，
  主效应量用 rank-biserial（不是 Hedges' g）。

## 2. 多组独立样本（≥3 组）

```
Shapiro-Wilk（每组）
  ├─ 全部正态
  │    ├─ 方差齐 → 单因素 ANOVA（主）+ Tukey HSD / 两两 Welch（Holm）
  │    └─ 方差不齐 → Welch ANOVA（主）+ 两两 Welch（Holm）
  └─ 存在非正态 → Kruskal-Wallis（主）+ 两两 Mann-Whitney（Holm，按 MW 的 p 校正）
```

主效应量：ANOVA / Welch ANOVA → η²（bootstrap 95% CI）；Kruskal-Wallis → ε²（bootstrap CI）。
`p_holm` 的基准写在 `posthoc.*.holm_basis`（`t_test` 或 `Mann-Whitney U p`）。
**禁止**：三组塞进两样本 t；用未校正的多重两两 t 代替整体检验。

## 3. 配对设计（已实现）

```
--paired --pair-col <id> --target <A> --paired-with <B>
  ├─ 必须：配对键唯一、A/B 一一对应（缺失任一侧的行丢弃并计数）
  ├─ 对差值做 Shapiro（3≤n≤5000；>5000 用 D'Agostino）
  ├─ 差值近似正态 → 配对 t（主：配对差均值、95% CI、Cohen's d_z）
  └─ 否则 → Wilcoxon 符号秩（主：配对 rank-biserial；零差用 zero_method=wilcox）
```

- 同时给出 `diff_mean / diff_sd / diff_median`、`mean_difference`（配对 CI）、
  `median_difference`（配对 resampling bootstrap CI）。
- 参数不全或列缺失 → **拒绝配对并写 limitations**，`p_value` 保持空；
  不会退回独立样本或相关性。
- 配对键重复 → 保留首行、计数并列入 `human_confirmation`。

## 4. 分类变量关联

- 2×2：Pearson 卡方（Yates 校正）；**期望频数 <5 时 Fisher 精确 p 作为主 p**
  （`primary_test` 与 `primary_p` 会改写成 Fisher）；
- r×c：Pearson 卡方；期望频数 <5 的格子较多时写明近似不可靠；
- 效应量：Cramér's V + bootstrap 95% CI（能算时）。

## 5. 相关分析

- Pearson r（Fisher z 95% CI）；Spearman ρ（只报点估计与 p，区间不硬给）；
- 多对相关同时检验 → 族内 Holm；并进入“全案例全局族”。

## 6. 多重比较：两个层次都要

1. **族内 Holm**：事后两两、相关对、分类关联各自族内；
2. **全案例全局 Holm**：该案例所有主检验 + 相关 + 分类关联合成一个族，
   写入每条推断的 `p_global_holm`，汇总在 `inference.global_holm`。

两个层次的校正值都保留；报告里注明用的是哪一个（`p_adjusted` 取全局 Holm）。

## 7. 主检验规范轨与顶层 legacy 口径

`primary_result` 是**主检验规范轨**的唯一事实源：`test / statistic_name / statistic / df /
p_raw / p_adjusted / estimand / effect_size{name,value,ci95} / selection_reason`。
`p_value_primary`、`effect_size_primary`、`test_primary`、`conclusion_primary`、
`inference.csv`、`report.md`、`audit_report.json` 由它派生；`p = 0.0` 是合法值
（用 `is not None` 判断）。

`result.json` 顶层 `p_value / effect_size / effect_size_name / ci_lower / ci_upper / test /
conclusion` 是**完整 legacy 兼容口径**：七个字段来自**同一个 legacy 检验**（v1 选择顺序：
Welch t / Student t → one-way ANOVA → Kruskal-Wallis → Welch ANOVA），同时写入
`legacy_result`，`headline_mode` 标注 `legacy_compat`。不得出现“test 写 Welch ANOVA、
p 取 ANOVA”的混搭；主检验与顶层口径两套都完整、可对照，**报告正文只用 primary_result**。
仅在纯相关任务中 Pearson 才成为顶层结果（`headline_mode=correlation`）；配对等没有 legacy
对应项时顶层取主检验口径（`headline_mode=primary`）。

## 8. 常见误用与替代

| 误用 | 替代 |
|-|-|
| 缺失当 0 / 整行删不报数 | 整行剔除并逐列计数（字典缺失码先处理） |
| 非正态小样本套 t 检验 | Mann-Whitney / Wilcoxon |
| 三组塞进两样本 t | ANOVA / Welch ANOVA / Kruskal-Wallis + 事后 |
| 只报 p 值 | 与主检验匹配的效应量 + 95% CI |
| 配对数据按独立样本 | 配对 t / Wilcoxon（`--paired`） |
| 反复换方法凑显著 | 预先选定的主检验 + 稳健性对照 |
| 未校正多重比较 | 族内 Holm + 全局 Holm |
| 把 Mann-Whitney 说成“中位数检验” | 解释为秩/分布差异，形状相近才可谈中位数 |
| 正态性 p>0.05 当成“已证明正态” | 只当作“未发现偏离”，并列稳健方法 |
