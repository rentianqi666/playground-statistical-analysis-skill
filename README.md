# rigorous-case-stats

可复核的科研统计分析 Skill：把一份带缺失、重复、异常值与单位问题的数据，
按「清洗留痕 → 假设检验 → 按设计选检验 → 效应量 + 95% CI → 结果解释」做成
能写进报告的 `result.json`。所有数字可由脚本、输入哈希与随机种子复算。

面向 Playground 题目 `challenge-c0e1e220`（统计分析与结果解读）。

## 30 秒入口

```bash
# 零参数：自动找 /input/case.json、/input/task.md、数据文件（也可在当前目录）
python scripts/analyze.py --out /app/output --seed 20260101

# 最稳：显式变量
python scripts/analyze.py --input examples/example_input.csv \
  --group group --target value --out ./out --seed 20260101

# 看结果
cat out/result.json      # 主交付物（primary_result 是唯一主检验记录）
cat out/report.md        # 人读报告
cat out/audit_report.json # 机器可读审计（输入/契约/QA/复现命令）
```

其它选项：`--paired --pair-col <id> --target <A> --paired-with <B>`；
`--auto-split median|tertile`（仅当任务要求比较且无分组列）；
`--alpha 0.01`；`--missing-codes "9999,-1"`；SQLite 用 `--input x.db --sql "..."`。

输入支持 CSV / TSV / Excel / JSON / SQLite。失败或降级会写进 `limitations`，
`status` 为 `complete/partial/failed`，**不会伪造缺失数字**。

## 自检与对照

```bash
python scripts/selftest.py                       # 34 项自检
python scripts/baseline_compare.py --input examples/example_input.csv \
  --group group --target value --out ./compare --repeats 3   # 基线 0/10 vs Skill 10/10
python scripts/check_package.py --dir .          # 文本/体积/frontmatter/凭证
```

最近结果：自检 34/34；对照 10/10 且三次重复稳定；示例见 `examples/example_run.md`；
测试矩阵见 `TEST_MATRIX.md`；方法决策记录见 `references/decision_log.md`。

## 设计要点

- **主检验唯一**：`primary_result` 一个对象决定检验、统计量、p、效应量、CI 与结论；
  别名/CSV/报告只从它派生（p=0.0 也保留）。
- **先检验再选法**：Shapiro（n>5000 用 D'Agostino）+ Levene；k≥3 不用两样本 t；
  配对用 `--paired`；参数与非参数并列。
- **效应量与主检验绑定**：t→Hedges g，MW/Wilcoxon→rank-biserial，ANOVA→η²，
  Kruskal→ε²，配对 t→Cohen's d_z；区间解释为参数估计精度。
- **缺失不做插补**：整行剔除并计数（字典缺失码 `missing_values` 优先）；
  异常值双规则标记但保留原值；重复编号单独报告。
- **多重比较两层**：族内 Holm + 全案例全局 Holm（`p_global_holm`）。
- **契约核验**：task.md 段落/表格/JSON 代码块/JSON Schema + case.json 契约键；
  逐项检查并做数值类型检查；缺失字段如实标记。
- **诚实失败**：SQLite 失败 → partial + 可见表；配对参数不全 → 拒绝；
  缺 scipy → 推断 not_computable；缺 matplotlib → 图 skipped。

## 目录

```
SKILL.md            Agent 调用说明（运行卡 + 流程 + 规则）
SUBMISSION.md       作品说明（好任务/好作品/好效果）
TEST_MATRIX.md      本地测试矩阵
scripts/            analyze / selftest / baseline_compare / check_package + lib/
references/         清洗、选法、效应量、图表、解释、数据库、schema、复现、对照、
                    异常、决策记录、result_schema.json
examples/           合成最小示例（含运行记录，标注为示例）
```

## 环境

Python ≥3.10；numpy、pandas 必需；scipy（推断）、matplotlib（图）可选，
缺失时自动降级并在结果中说明；SQLite 用标准库。

## 许可

未声明许可证即保留全部权利；内容仅用于本题评审与学习。
