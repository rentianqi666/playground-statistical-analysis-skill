# rigorous-case-stats

可复核的科研统计分析 Skill：把一份带缺失值、重复记录、异常值和单位问题的数据，
按“清洗留痕 → 假设检验 → 选对方法 → 效应量 + 95% CI → 结果解释”的流程做成
能写进报告的 `result.json`。所有数字可由脚本、输入哈希与随机种子复算。

面向 Playground 题目 `challenge-c0e1e220`（统计分析与结果解读）。

## 快速开始

```bash
# 1) 自检（15 项：7 类情形 + 确定性 + 输出契约）
python scripts/selftest.py

# 2) 跑一份数据
python scripts/analyze.py --input examples/example_input.csv \
  --group group --target value --out ./out --seed 20260101

# 3) 看结果
cat out/result.json      # 主交付物
cat out/report.md        # 人读报告
```

输入可以是 CSV / TSV / Excel / JSON / SQLite；`--sql` 指定查询，
`--case-json` + `--task-md` 可让脚本自动发现数据与输出契约字段。

## 输出

`result.json` 固定包含 `case_id`、`status`（`complete/partial/failed`）与：
清洗计数、描述统计、Shapiro/Levene、推断结果、效应量与 95% CI、图、不确定性、
限制、人工确认点、来源与 sha256、变更记录、运行清单、契约核验。
另附 `cleaned_data.csv`、`descriptive.csv`、`inference.csv`、`cleaning_log.json`、
`run_meta.json`、`report.md`、`figures/`、`logs/run.log`。

## 设计要点

- **先检验再选法**：Shapiro-Wilk + Levene；k≥3 不用两样本 t；参数与非参数并列。
- **效应量 + 区间**：Hedges' g、均值差、η²（bootstrap CI）、rank-biserial、
  Cramér's V、Fisher-z；区间不等于个体取值范围。
- **缺失不做插补**：整行剔除并记录删除行数与每列缺失数；异常值标记但保留原值，
  另给敏感性结果。
- **单位不明就追问**：写入 `uncertainty.units_ambiguous` 与 `human_confirmation`。
- **诚实失败**：缺依赖/小样本/零方差/全缺失/数据库失败分别降级并写明原因。

## 对照（示例数据）

`scripts/baseline_compare.py` 用同一输入对比“基线（未校正两两 t 检验、无清洗记录）”
与本 Skill；检查表基线 0/10、Skill 10/10，两组原始输出并存可复核。
详见 `examples/example_run.md` 与 `SUBMISSION.md`。

## 目录

```
SKILL.md            Agent 调用说明（YAML frontmatter + 流程 + 规则）
SUBMISSION.md       作品说明（好任务/好作品/好效果）
scripts/            analyze / selftest / baseline_compare / check_package + lib/
references/         清洗、选法、效应量、图表、解释、数据库、schema、复现、对照、异常
examples/           合成最小示例（含运行记录，标注为示例）
```

## 环境

Python ≥3.10；numpy、pandas 必需；scipy（推断）、matplotlib（图）可选，
缺失时自动降级并在结果中说明。

## 许可

未声明许可证即保留全部权利；内容仅用于本题评审与学习。
