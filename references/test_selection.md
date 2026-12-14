# 检验方法选择决策树（与 `scripts/lib/stats_core.py` 对应）

先看数据能不能检验，再决定用什么方法。**不因为结果不显著就换方法**；
参数与非参数结果始终并列给出，主检验只选一次。

## 0. 前置条件

| 条件 | 要求 |
|-|-|
| 两组比较 | 每组 n ≥ 2；正态性检验要求 n ≥ 3 |
| 多组比较 | 每组 n ≥ 2，组数 ≥ 3 |
| 相关分析 | 完整配对 ≥ 4 |
| 交叉表 | 每格期望频数尽量 ≥5，2×2 表用 Fisher 校正 |
| 配对设计 | 必须能按受试者/样本配对（主键列） |

## 1. 两组独立样本

```
Shapiro-Wilk（每组，n≥3）
  ├─ 两组都正态（p>0.05）
  │    └─ Levene（center=median）
  │         ├─ 方差齐（p>0.05）→ Student t 检验（主），同时报 Welch 与 Mann-Whitney
  │         └─ 方差不齐 → Welch t 检验（主），同时报 Student 与 Mann-Whitney
  └─ 至少一组非正态
       ├─ 两组 n≥30 → Welch t（主，CLT 近似，注明需用 Mann-Whitney 复核）
       └─ 存在 n<30 → Mann-Whitney U（主），同时报 Welch/Student t 供对照
```

效应量：Hedges' g（标准化均值差）+ 均值差（原始单位）及其 95% CI；
Mann-Whitney 主时附 rank-biserial r 及 bootstrap 区间。

## 2. 多组独立样本（≥3 组）

```
Shapiro-Wilk（每组）
  ├─ 全部正态
  │    ├─ 方差齐 → 单因素 ANOVA（主）+ Tukey HSD 事后检验
  │    └─ 方差不齐 → Welch ANOVA（主）+ 两两 Welch t（Holm 校正）
  └─ 存在非正态 → Kruskal-Wallis（主）+ 两两 Mann-Whitney（Holm 校正）
```

效应量：η²（组间方差占比）、ω²（偏差校正）、Kruskal-Wallis 时附 ε²；
两两比较给 Hedges' g + 95% CI。

**禁止**：三组及以上塞进两样本 t 检验；用“两两 t 检验都不校正”代替整体检验。

## 3. 配对设计

- 配对 t 检验（差值近似正态）；差值非正态 → Wilcoxon 符号秩检验；
- 报告配对差均值、差值的 95% CI 与配对效应量；
- 若无法确认配对关系，按独立样本处理并在 `limitations` 注明。

## 4. 分类变量关联

- 2×2 表：Pearson 卡方（Yates 校正）；期望频数 <5 时以 Fisher 精确检验为主；
- r×c 表：Pearson 卡方；期望频数 <5 的格子较多时注明卡方近似不可靠；
- 效应量：Cramér's V（附 bootstrap 95% CI，能算时）。

## 5. 相关分析

- 双变量正态 → Pearson r（Fisher z 转换给 95% CI）；
- 非正态 / 有等级 → Spearman ρ（主要看方向与 p，区间不强行给）；
- 多对相关同时检验 → Holm 校正 p 值（`p_holm`）。

## 6. 多重比较

默认 Holm-Bonferroni（控制族错误率，比 Bonferroni 更有功效）：
同一案例内的相关/关联检验为一族；组间两两比较另成一族。
同时输出校正前后 p 值，报告中注明“校正后”。

## 7. 常见误用与替代

| 误用 | 替代 |
|-|-|
| 缺失当 0 | 整行剔除并记录（或按字典规则处理） |
| 非正态小样本套 t 检验 | Mann-Whitney / Wilcoxon |
| 三组塞进两样本 t | ANOVA / Kruskal-Wallis + 事后检验 |
| 只报 p 值 | 效应量 + 95% CI |
| 反复换方法直到 p<0.05 | 预先选定的主检验 + 稳健性对照 |
| 不校正的多重比较 | Holm / BH |

