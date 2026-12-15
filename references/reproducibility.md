# 可复现性约定

目标：别人拿着同一份输入与同一份脚本，能复算出同一组数字。

## 固定项

- 随机种子：默认 `20260101`（bootstrap 2000 次、图抖动、`--seed` 可改）；
- 显著性水平：`--alpha`（默认 0.05），贯穿正态性/方差齐性判断、效应量选择、
  结论句措辞与显著性判断（`analysis.alpha`、`qa.alpha_used`）；
- 排序：变量按原始列顺序、组按首次出现顺序、JSON 键稳定；
- 舍入：`result.json` 数值 6 位有效数字；CSV 全精度；报告 3–4 位有效数字；
- 图：Agg 后端、固定 DPI、固定抖动种子；
- 环境：`run_meta.json` 记录 Python 与 numpy/pandas/scipy/matplotlib 版本。

## 复算步骤

1. 取 `result.json > data.source.sha256` 对应的输入文件；
2. 按 `audit_report.json > reproduce.command`（或 `run_manifest.argv`）重跑：

```bash
python scripts/analyze.py --input <文件> --group <分组> --target <结局> \
  --out <新目录> --seed 20260101 --alpha 0.05
```

3. 对比新 `result.json` 与旧的 `primary_result` / `descriptive` / `inference` 段；
   数值应逐位一致（按 6 位有效数字显示）。
4. 检查 `qa.alias_p_matches_primary_result` 与 `qa.alias_effect_matches_primary_result`
   为 true（主检验、别名、报告一致）。

## 依赖

- 必需：Python ≥ 3.10、numpy、pandas；
- 推断统计：scipy（缺失时 `status=partial`，描述统计仍可用）；
- 图表：matplotlib（缺失时图记 `skipped`）；
- Excel：openpyxl；SQLite：标准库 sqlite3；
- 安装：`python -m pip install numpy pandas scipy matplotlib openpyxl`

## 确定性证据

- `scripts/selftest.py`：两次运行 result.json 除时间戳/命令行外逐字节一致；
- `scripts/baseline_compare.py --repeats 3`：三次 Skill 结果的稳定哈希完全一致，
  记录耗时与退出码。

## 常见“不可复现”原因与处理

| 原因 | 处理 |
|-|-|
| 未固定种子 | 强制 `--seed` |
| 字典遍历顺序 | JSON 按代码固定顺序输出 |
| 浮点累计误差 | 统一 6 位有效数字输出 |
| 列名大小写/空格 | 载入时 strip 列名 |
| 中途手工改数 | 禁止：改动必须写进 `cleaning_log.json` |
| 换机器后 alpha/阈值不同 | 用 `--alpha` 显式记录并写进 run_manifest |
