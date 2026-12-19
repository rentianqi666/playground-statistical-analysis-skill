# rigorous-case-stats (v5)

一个面向科研统计分析的 Agent Skill：**先准备真实输入 → Agent 预声明分析方法与 fallback → 实际执行 → 独立复算验证 → 动态回填 output_contract**。统计数字不靠猜，也不在看 p 值后换方法。

适用于 `/input/case.json` + `task.md` + 材料（数据字典、CSV/TSV/`.data`/Excel/JSON/只读 SQLite）的固定科研案例，最终输出 `/app/output/result.json` 及其证据。

## 为什么做它

真实科研数据通常不是一张干净的表：有无表头导出、文本/数值混合、SQLite 里的 notes/provenance 表、缺失编码、重复记录、离群值、字典单位不一致、以及每个案例不同的 `output_contract`。多数统计脚本只报告一串数字，缺少可复核的计算依据。

本 Skill 将这些环节拆成可检查的四段：

1. **prepare**：只读真实材料，记录输入来源、哈希、表头/SQLite 选表证据、缺失码、数据字典和契约；不猜主检验。
2. **Agent plan**：Agent 读取任务和 bootstrap 后，在 `analysis_plan.json` 中预声明每道题的变量、方法、假设 fallback、多重比较与缺失/重复策略。
3. **execute**：按计划执行描述统计、假设诊断、检验、效应量、95% CI、posthoc 和跨问题多重比较；不从数据中自动挑选“显著”的方法。
4. **independent verify**：验证器从原始文件重新读入，用独立的 scipy/numpy 公式复算每个受支持的方法、效应量与 CI，并检查行账、合同、文件和报告。

## 快速开始

```bash
# 1. 准备（默认 /input -> /app/work）
python /skills/weekly-skill/scripts/prepare_case.py --work /app/work

# 2. 阅读 /app/work/bootstrap.json、analysis_plan.template.json 与 /input/task.md，
#    由 Agent 写 /app/work/analysis_plan.json（方法必须预声明）
#    若 bootstrap 报告 header/SQLite 选表 ambiguous，必须在计划中明确解决。

# 3. 执行（默认自动调用独立验证器）
python /skills/weekly-skill/scripts/run_case.py --work /app/work --output /app/output

# 4. 可选/复核：再次独立验证
python /skills/weekly-skill/scripts/verify_output.py --work /app/work --output /app/output
```

`run_case.py` 不是“跑完就算”：请检查 `result.json` 的 `verification_status`、`status`、`contract_status` 和 `contract_report`。`verification_status` 不是 `passed` 时，按 `verification.json` 与 blocked reason 修正计划并重跑。`--no-verify` 仅用于调试。

## 核心能力

- **真实输入适配**
  - CSV/TSV/`.txt`/`.data`，支持无表头识别与数值主导表头推断，并记录证据；
  - Excel/JSON 表；
  - 只读 SQLite（`mode=ro`），跳过 notes/readme/provenance 等非数据表；若选表有歧义要求 Agent 在计划中指定；
  - case/数据字典声明的缺失编码与常见 NA token；不插补；
  - 重复行默认保留并报告；显式计划/任务规则才 `exclude_exact_rows`；
  - IQR 1.5× 与 MAD robust z 离群值标记（不删除）；
  - 数据字典单位进入报告（不从变量名/数据值猜单位）。
- **Agent 计划**
  - 两独立组：Welch t / Student t / Mann-Whitney U；
  - 多组：Welch ANOVA / 单因素 ANOVA / Kruskal-Wallis；
  - 相关：Pearson / Spearman；
  - 配对：配对 t / Wilcoxon 符号秩；
  - 分类：卡方 / Fisher 精确（2×2）；
  - 预声明 fallback 条件，执行时只按诊断结果触发；无计划/无方法 = blocked，不猜；
  - 顶层 `multiple_comparison`（none/holm/bh）与组内 `posthoc`（holm/tukey）。
- **动态 output_contract**
  - 发现 case 顶层/嵌套 `output_contract`、路径引用，或显式命名的合同文件（`output_contract*`、`output-contract*`、无扩展名、嵌套目录）；
  - 支持 JSON Schema、`required_fields`/`optional_fields`、`fields`、字段列表、JSON 字符串、Markdown/文本字段表；
  - 根层必填字段按英文/中文字段语义映射（含类型感知：例如 `效应量` 根据类型取数值或名称）；
  - 嵌套对象/数组递归适配；
  - 系统/计算字段优先且受保护；Agent 的 `contract_values` 只用于非计算的叙述/产物字段，计算字段会被拒绝并记录；
  - 必填字段无法映射时落 `null` + 原因，状态诚实降级，不伪造。
- **独立验证**
  - 验证器不导入分析器的 `plan_exec`/`stats_core` 计算逻辑，而是直接从原始文件重算；
  - 覆盖 p、统计量、自由度、效应量、95% CI、posthoc 成对效应/CI、多重校正、n/缺失/重复行账；
  - 校验计划→fallback 链（未触发条件、缺失声明、非法目标）；
  - 校验合同根层/嵌套必填与类型、输出文件、报告一致性、严格 JSON；
  - 篡改任一数字/CI/n/合同字段/报告结论会被判 `failed`；未支持的方法/blocked 题/缺合同会被标 `unverified`，不会假装通过。
- **可复现**
  - 默认随机种子 20260101，bootstrap 2000 次；
  - 记录原始文件 SHA-256、环境版本、计划哈希、输入/表头/选表证据、清洗计数和变更记录；
  - 所有数字均由脚本生成，报告结论与 `result.json` 对应。

## 数据与统计口径

- 效应量：Hedges' g、rank-biserial r、eta²/epsilon²、Pearson r、Spearman rho、Cohen's d_z（配对）、matched-pairs rank-biserial、Cramér's V、odds ratio。
- 95% CI：解析近似/精确（Hedges' g、均值差、Pearson Fisher z、配对 d_z、odds ratio）或固定种子的 bootstrap（eta²/epsilon²、rank-biserial、Spearman、Cramér's V、Wilcoxon）。
- 正态性规则默认 `clt_n30`：组 n≥30 时不以 Shapiro 门槛阻断参数方法；可用 `normality_rule` 显式改为 `strict`/`none`。计划中声明的 fallback 才会触发。
- 本版本仅支持 `alpha=0.05` 与 95% CI。任务要求其他水平时，会明确标为 blocked/limitation。
- 多重比较：顶层 `multiple_comparison` 控制跨问题校正；组内 `posthoc` 控制成对比较。未声明时顶层为 none、组内为 holm（随实现）。
- 结果解释：只报告观察数据中的关联/差异，不作因果断言；不显著不等于等价；CI 不是个体取值范围；假设/缺失/设计/单位限制会列在 `uncertainties`、`limitations` 和报告中。

## 输入/输出

输入（典型）：

```
/input/case.json
/input/task.md
/input/材料...（CSV/TSV/.data/Excel/JSON/只读 SQLite、数据字典、output-contract 文档）
```

输出（`/app/output`）：

- `result.json`：根层合同字段 + 规范结果 + `data_quality`、`descriptive`、`analysis_results`、`primary_result`、`sources`、`input_provenance`、`contract_report`、`verification` 等。
- `report.md`：来源与单位、方法、描述统计、假设诊断、结果、posthoc、图表、局限性。
- `cleaned_table.csv` / `raw_snapshot.csv` / `descriptive.csv`
- `figures/*.png` + `figures/index.json`（图选择依据、purpose、caption、sha256）
- `analysis_plan.json`、`run.json`、`verification.json`（以及验证 stdout/stderr 文件若有）。

## 文件地图

| 路径 | 作用 |
|---|---|
| `SKILL.md` | Agent 执行入口与不可违反规则 |
| `scripts/prepare_case.py` | 输入/字典/合同发现、数据适配、计划和 bootstrap |
| `scripts/run_case.py` | 按计划执行、构建结果与报告、自动验证 |
| `scripts/verify_output.py` | 独立验证器与最终状态回写 |
| `scripts/lib/case_adapter.py` | 数据发现、表头/SQLite 选表、缺失码、合同解析 |
| `scripts/lib/plan_exec.py` | 计划验证/执行、假设与 fallback 链 |
| `scripts/lib/stats_core.py` | 统计计算、效应量与 CI |
| `scripts/lib/contract_result.py` | 动态合同根层/嵌套填充与中英文字段映射 |
| `scripts/lib/verify_math.py` | 独立 scipy/numpy 复算公式 |
| `references/plan-schema.md` | 计划字段、方法/条件/fallback 精确说明 |
| `references/data-and-contract.md` | 输入、表头/SQLite、缺失、合同形态与映射 |
| `references/methods-and-interpretation.md` | 方法、效应量、CI、多重比较、解释边界 |
| `references/verification-and-reproducibility.md` | 验证检查、容差、种子、篡改测试 |
| `references/troubleshooting.md` | 失败模式与恢复 |
| `examples/minimal_demo/` | 合成最小示例（输入、计划、调用、示意输出；不是正式案例结果） |

## 验证与证据

本仓库本地执行过以下检查（详见 `TEST_MATRIX.md`；均为公开 UCI 原始快照/自造数据上的本地回归，不代表官方评分）：

- 无表头 `.data`：Iris 150 行、Wine 178 行、Concrete 1030 行；
- 带表头 CSV 与 SQLite：notes 1000 行 + observations 150 行时选择 observations；
- 合同形态：list、fields、properties-only、JSON 字符串、required_fields、plain map、独立 JSON/Markdown/无扩展名文件；
- 中文字段合同、类型感知效应量合同、嵌套 `primary_result`/`results[]`/`data_quality` 合同；
- 方法：Student/Welch t、ANOVA、Welch ANOVA、Kruskal、Mann-Whitney、Pearson、Spearman、paired t、Wilcoxon、chi-square、Fisher；
- 缺失码（case 字段与字典文本）、显式重复排除、fallback 链、跨问题 Holm；
- 负例：无计划/无方法阻断、合同缺必填/类型错、p/CI/n/合同/报告篡改均被验证器拦截。

`scripts/selftest.py` 提供不依赖公开 UCI 文件的内置合成自检，当前通过 **19/19** 项。公开 UCI 本地回归的四个输入（Iris raw、Wine raw、Concrete CSV、notes/observations SQLite）在显式测试合同下均得到 `verification_status=passed`（本地独立检查 51/51、51/51、52/52、51/51）。`verification.json` 是每个案例单独生成的验证证据，不包含在本仓库中。

## 依赖与运行环境

- Python 3.10+（在 Python 3.12 上测试）
- numpy、pandas、scipy、matplotlib
- 无需联网；SQLite 使用标准库只读打开
- 本 Skill 不执行下载、不读取未声明的外部数据、不写入 `/input`

`requirements.txt` 列出最低依赖；实际版本写入每个案例的 `run.json.versions`。

## 边界与不适用

- 仅 2×2 Fisher；无分层/纵向/混合模型、生存分析、等价性检验、缺失多重插补、因果推断；
- 仅 alpha 0.05 / 95% CI；
- `paired_by` 会被记录，但当前版本按宽表配对执行；
- 相关性的线性/异常值敏感性是诊断与可视化判断，未作为形式化自动门控；
- 方法选择由预声明计划驱动，不自动“探矿”选显著方法；
- 合同字段超过本版本语义映射能力时，需要 Agent 通过 `contract_values` 提供非计算字段，或诚实保留 null/limitation。

## 作品链接

- GitHub：https://github.com/rentianqi666/playground-statistical-analysis-skill
- 提交目录根：`SKILL.md`
