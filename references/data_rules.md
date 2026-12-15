# 数据清洗规则（与 `scripts/lib/clean.py` 一致）

每个动作都可复算：规则名、受影响行/列数、样本值写入 `cleaning_log.json`，
并在 `result.json > cleaning` 复述。**不插补、不静默删除、不编造缺失。**

## 1. 缺失值（missing）

缺失码来源：① `case.json` 的 `missing_values` / `missing_codes` / `sentinel_values` /
`sentinel_codes` / `na_values` / `null_values`（可为列表，或 `{列名: [码]}` 映射）；
② 内置标记 `NA, N/A, NaN, NULL, None, NIL, Missing, ?, -, --, ., 空, 缺失, 无, #N/A, n.a.`；
③ 命令行 `--missing-codes`。数值列里的数值型缺失码（如 `9999`）按数值比较替换。

处理规则：

- 默认整行剔除（listwise），只对参与该次分析的变量判断；逐列统计缺失数与比例；
- 记录 `na_tokens_replaced` 与被剔除行数（`cleaning.dropped_rows`）；
- 参数检验要求每组独立完整；样本量变化必须报告；
- 绝不把缺失当 0，也不用均值插补后当原始数据报出；
- 缺失码只按字典/命令行指定处理，**不全局猜测**（如 `9999` 仅在声明时替换）。

## 2. 重复记录（duplicates）

- 完全相同的行：保留第一行、删除其余，删除数与位置写入 `cleaning.duplicates`；
- **重复编号 ≠ 重复行**：编号列（`id/_id/subject/sample/record/…`，且唯一值占比 >0.9）
  中同一编号出现多行时，单独写入 `cleaning.duplicates.duplicate_ids`，
  并列入 `human_confirmation`——它们可能是同一对象的重复测量而不是重复导入；
- 敏感性对照：`cleaning.duplicates.sensitivity_kept_duplicates` 给出“保留重复行”
  与“删除重复行”两种口径下每组 n 与均值（`changed_after_deduplication` 标出是否改变结论）。

## 3. 类型与单位（coercion / units）

`strip_units` 规则：允许千分位逗号、百分号、Unicode 负号/全角逗号、数字后带单位
（`12.5 mg/L`）。转换失败（`ND`、`<0.01`、`abc`）→ 该单元格缺失并计数，
样本值写入 `coercion_failures`，**不猜测、不填 0**。

百分号换算：`25%` → `0.25`，同时在 `coercion.percent_to_proportion` 与
`coercion.scale_changes` 记录原值口径、目标尺度、条数——因为换单位后 `%` 标签
不再适用，报告与图必须用同一尺度。若无法确认任务期望比例还是百分数，列入
`human_confirmation`。

单位识别与 `data.units`：只从列名括号/单位 token 读；**未标注单位不做换算**，
列入 `uncertainty.units_ambiguous`。

## 4. 异常值（outliers）

双规则标记，全部保留原值：

- IQR 1.5×：`< Q1−1.5·IQR` 或 `> Q3+1.5·IQR` → `iqr_outliers`；
- MAD 稳健 z：`0.6745·(x−median)/MAD`，`|z|>3.5` → `mad_outliers`；
- 两条都命中 → `both_flags`（**双规则共识异常**，敏感性分析用它做剔除版）。

`cleaning.outliers.flag_semantics` 明确区分“单规则命中”与“共识命中”；
`cleaning.sensitivity_outliers` 给出剔除共识异常后的组均值参考；主分析保留原值。
IQR 为 0 时只用 MAD 规则并注明；样本量 <4 的列跳过标记。

## 5. 变量角色

- 数值列：描述统计、组间比较、相关分析；
- 分类列：水平数 2–12 可作为分组变量；
- **数值型类别编码**：列名含 `group/class/category/species/type/code/sex/…` 且
  水平数 2–12 时，进入分组候选并记入 `data.variable_types.group_like_numeric`
  （如 Wine 的 class=1/2/3）；不会仅凭“唯一值少”就把连续测量当类别；
- ID 型列：`id/subject/sample/record/...` 且唯一率 >90% → 记入 `id_like_excluded`，
  不参与分组默认候选，也不作为默认结局变量；
- 全缺失/仅 1 个水平的列：不参与分析但保留在清洗日志。

## 6. 边界情形

| 情形 | 处理 |
|-|-|
| 空表 / 0 行 | `status=failed`，写明原因 |
| 某列全缺失 | 记录并跳过；`status=partial` |
| 组内方差为 0 | 记录 `zero_variance`；全组常数 → `not_computable` |
| 组内 n<3 | 不做正态性检验；推断 `not_computable` |
| 清洗后 n<20 | `status=partial`，只作描述性参考 |
| 组数 >12 | 不当作默认分组变量 |
| 异常值的“单个规则命中” | 保留、只记录；不据此删值 |
