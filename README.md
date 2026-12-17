# rigorous-case-stats

可复核的科研统计分析 Skill：把一份带缺失、重复、异常值与单位问题的数据，
按「清洗留痕 → 假设检验 → 按设计选检验 → 效应量 + 95% CI → 结果解释」做成
能写进报告的 `result.json`。所有数字可由脚本、输入哈希与随机种子复算。

面向 Playground 题目 `challenge-c0e1e220`（统计分析与结果解读）。

## 30 秒入口

```bash
# 推荐：显式给出任务点名的输入/分组/结局
python scripts/analyze.py --case-json /input/case.json --task-md /input/task.md \
  --input /input/data.csv --group <group_col> --target <target_col> \
  --out /app/output --seed 20260101

# 兜底：没给参数时才自动找 /input/case.json、/input/task.md、数据文件（也可在当前目录）
python scripts/analyze.py --out /app/output --seed 20260101

# 看结果
cat out/result.json      # 主交付物（顶层 legacy 兼容口径 + primary_result 主检验规范口径）
cat out/report.md        # 人读报告
cat out/audit_report.json # 机器可读审计（输入/契约/QA/复现命令）
```

其它选项：`--paired --pair-col <id> --target <A> --paired-with <B>`；
`--auto-split median|tertile`（仅当任务要求比较且无分组列）；
`--alpha 0.01`；`--missing-codes "9999,-1"`；`--contract-file <path>`；
SQLite 用 `--input x.db --sql "..."`。自动发现 `/input/output_contract*` 并解析。

输入支持 CSV / TSV / Excel / JSON / SQLite。失败或降级会写进 `limitations`，
`status`（= `analysis_status`）为 `complete/partial/failed`；`contract_status`
（`complete/partial/unknown`）单独报告契约满足度；`delivery_status` 综合交付状态；
**不会伪造缺失数字**。

## 自检与对照

```bash
python scripts/selftest.py                       # 58 项自检
python scripts/baseline_compare.py --input examples/example_input.csv \
  --group group --target value --out ./compare --repeats 3   # 基线 0/10 vs Skill 10/10
python scripts/check_package.py --dir .          # 文本/体积/frontmatter/凭证
```

最近结果：自检 58/58；对照 10/10 且三次重复稳定；示例见 `examples/example_run.md`；
测试矩阵见 `TEST_MATRIX.md`；方法决策记录见 `references/decision_log.md`。

## 设计要点

- **两套完整口径**：`primary_result`（统计主检验）与顶层 legacy 兼容口径（v1 选择顺序）；
  顶层 `test/p_value/effect/CI/conclusion` 来自同一个 legacy 检验（`legacy_result`），
  不再混搭；报告正文只用 `primary_result`。
- **先检验再选法**：Shapiro（n>5000 用 D'Agostino）+ Levene；k≥3 不用两样本 t；
  配对用 `--paired`；参数与非参数并列。
- **效应量与主检验绑定**：t→Hedges g，MW/Wilcoxon→rank-biserial，ANOVA→η²，
  Kruskal→ε²，配对 t→Cohen's d_z；区间解释为参数估计精度。
- **缺失不做插补**：整行剔除并计数（字典缺失码 `missing_values` 优先）；
  异常值双规则标记但保留原值；重复编号单独报告。
- **多重比较两层**：族内 Holm + 全案例全局 Holm（`p_global_holm`）。
- **契约核验**：task.md 段落/表格/JSON 代码块/JSON Schema、case.json 契约键，以及独立的
  `output_contract*` 文档（自动发现）；必填只认 `required`（`properties` 是可选）、
  语义别名映射写入 `mapped`，并把**原始必填字段**真正写到 result.json 顶层
  （`emitted_from_alias`）；无契约 `contract_status=unknown`；缺失字段如实标记。
- **状态与来源**：`analysis_status`/`contract_status`/`delivery_status` 分离；
  `analysis.parameter_sources`、`comparison.group_source` 记录 explicit/task.md/inferred；
  **不静默回退 Pearson**（只有纯相关任务才以相关为顶层）。
- **图选择**：组间比较不机械加相关散点；相关/配对保留散点；每图记录 purpose/selection_reason。
- **数值类别分组**：只有 task.md 点名该列时才默认分组（`group_like_used`），
  显式 `--group` 最高优先。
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
