# 效应量与置信区间（与 `stats_core.py` 公式一致）

结论必须回答三件事：**有没有差异（p 值）、差异多大（效应量）、估计有多确定（95% CI）。**
效应量必须与**主检验**的估计目标一致（绑定表见第 7 节），不能张冠李戴。

## 1. Hedges' g（两组均值差，标准化）

```
d = (mean1 - mean2) / s_pooled
s_pooled = sqrt(((n1-1)s1² + (n2-1)s2²) / (n1+n2-2))
J = 1 - 3/(4(n1+n2)-9)         # 小样本偏差校正
g = d * J
SE(g) ≈ sqrt((n1+n2)/(n1·n2) + g² / (2(n1+n2)))
95% CI: g ± t(0.975, n1+n2-2) · SE(g)
```

- 方向：正数表示组 1 均值更大；经验阈值 |g| ≈ 0.2 小 / 0.5 中 / 0.8 大（仅参考）；
- **区间不再重复乘 J**（J 已包含在 g 与 SE 中）；SE 的方差项用 g² 而不是 d²；
- 区间跨 0 = 在 95% 置信水平下不能排除无差异。

## 2. 原始单位均值差

```
diff = mean1 - mean2
SE = sqrt(s1²/n1 + s2²/n2)
df = Welch–Satterthwaite
95% CI: diff ± t(0.975, df) · SE
```

## 3. 多组：η²、ω²、ε²

```
η² = SS_between / SS_total                       （ANOVA / Welch ANOVA 主检验）
ω² = (SS_between - (k-1)·MS_within) / (SS_total + MS_within)
ε² = (H - k + 1) / (n - k)                       （Kruskal-Wallis 主检验）
```

- η² 与 ε² 都给 **percentile bootstrap 95% CI**（`eta_squared_ci95` / `epsilon_squared_ci95`，
  默认 2000 次、seed=20260101）；
- 报告时同时给组均值与区间；η² 有向上偏差，ω² 是偏差校正参考；
- Kruskal-Wallis 主检验时，主效应量是 ε²，**不是** Hedges' g 或 η²。

## 4. 秩检验

- 独立两组：rank-biserial `r = 2U/(n1·n2) − 1`，bootstrap CI；
- 配对：matched-pairs rank-biserial `r = (W+ − W−)/(W+ + W−)`（去掉零差后按 |差值| 编秩），
  配对 resampling bootstrap CI。

两者都取值 [−1,1]，正数表示组 1 / 测量 A 更大；
**Mann-Whitney / Wilcoxon 检验的是分布/秩差异**，形状相近时才可谈中位数差异。

## 5. 配对设计

```
d_z = mean(diff) / sd(diff)
SE(d_z) ≈ sqrt(1/n + d_z²/(2n))
95% CI: d_z ± t(0.975, n−1)·SE(d_z)
配对差均值 CI: mean(diff) ± t(0.975, n−1)·sd(diff)/√n
配对差中位数 CI: 配对 resampling percentile bootstrap
```

## 6. 分类关联与相关

- Cramér's V = sqrt(χ²/(n·(min(r,c)−1)))；区间 bootstrap（能算时）；
  2×2 期望频数 <5 时 Fisher 精确 p 为主 p；
- Pearson r 区间：Fisher z，`z = atanh(r)`，`SE = 1/√(n−3)`；
- Spearman ρ 只给点估计与 p（不做闭式区间）；
- 多对相关/关联做 Holm（族内 + 全局）。

## 7. 主检验与效应量绑定（`effect_size_primary`）

| 主检验 | 主效应量 | 区间来源 |
|-|-|-|
| Student t / Welch t | Hedges' g | g ± t·SE(g) |
| Mann-Whitney U | rank-biserial r | bootstrap |
| ANOVA / Welch ANOVA | η² | bootstrap |
| Kruskal-Wallis | ε² | bootstrap |
| 配对 t | Cohen's d_z | d_z ± t·SE(d_z) |
| Wilcoxon 符号秩 | matched-pairs rank-biserial | 配对 bootstrap |
| 卡方 / Fisher（2×2） | Cramér's V | bootstrap（能算时） |
| Pearson 相关 | Pearson r | Fisher z |

`result.primary_result.effect_size` 与顶层别名 `effect_size/effect_size_name/ci_lower/
ci_upper` 都是这个绑定后的对象；`effect_sizes.primary` 同源。

## 8. 区间怎么读

- 95% CI 是**参数估计**的不确定性：重复抽样 100 次，约 95 次覆盖真值；
- **不是** 95% 个体取值范围，也不是“有 95% 概率真值在区间内”；
- 窄区间不等于差异大；区间跨 0 与 p>α 应保持一致。

## 9. 舍入与精度

- `result.json` 数值保留 6 位有效数字；p 值同为 `p_raw`，**0.0 也保留**；
- p 值可能因浮点下溢显示为 0；报告可写 `p < 阈值` 并保留原始值；
- CSV 表保留全精度；报告正文按 3–4 位有效数字引用。
