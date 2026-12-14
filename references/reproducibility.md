# 可复现性约定

目标是“别人拿着同一份输入与同一份脚本，能复算出同一组数字”。

## 固定项

- 随机种子：默认 `20260101`，bootstrap 用 `numpy.random.default_rng(seed)`，
  百分位 CI 2000 次；同一 seed 同一数据 → 同一区间；
- 排序：变量按原始列顺序、组按首次出现顺序、JSON 键稳定；
- 舍入：`result.json` 数值 6 位有效数字；CSV 全精度；报告正文 3–4 位有效数字；
- 图：Agg 后端、固定 DPI、固定抖动种子，无交互元素；
- 环境：`run_meta.json` 记录 Python 与 numpy/pandas/scipy/matplotlib 版本。

## 复算步骤

1. 取 `result.json > sources.data_sha256` 对应的输入文件；
2. 按 `run_manifest.argv` 中的参数重跑：

```bash
python scripts/analyze.py --input <文件> --group <分组> --target <结局> \
  --out <新目录> --seed 20260101
```

3. 对比新 `result.json` 与旧的 `analysis` / `descriptive` / `inference` 段；
   数值应逐位一致（浮点显示按 6 位有效数字）。

## 依赖

- 必需：Python ≥ 3.10、numpy、pandas；
- 推断统计：scipy（缺失时 `status=partial`，描述统计仍可用）；
- 图表：matplotlib（缺失时图记 `skipped`）；
- Excel：openpyxl（读取 .xlsx）；
- 安装：`python -m pip install numpy pandas scipy matplotlib openpyxl`

## 常见“不可复现”原因与处理

| 原因 | 处理 |
|-|-|
| 未固定种子 | 本 Skill 强制 `--seed` |
| 字典遍历顺序 | JSON 输出按代码固定顺序 |
| 浮点累计误差 | 统一 6 位有效数字输出 |
| 列名大小写/空格 | 载入时 strip 列名 |
| 中途手工改数 | 禁止：所有改动必须体现在 `cleaning_log.json` |

