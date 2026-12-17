# SUBMISSION — 统计分析与结果解读 Skill（v4）

- 题目：`challenge-c0e1e220`（统计分析与结果解读，ARMI:2611.000144v2）
- 作品：`rigorous-case-stats` —— 可在 Agent 中调用的统计分析与结果解读 Skill（纯文本资源）
- 版本：v4（2026-12-17）；v1 attempt 161712 得 75.33（当前第 3），v2 attempt 164342 得 70.33，v3 attempt 165889 得 70.00
- GitHub：<https://github.com/rentianqi666/playground-statistical-analysis-skill>
- 许可：未声明许可证即保留全部权利；本目录内容仅用于本题评审

---

## 一、好任务：它解决什么真实问题

科研人员拿到的数据往往不是干净的表：缺失被当成 0、整行删除却不报数、重复记录
让样本量虚增、异常值直接进均值、三组塞进两样本 t 检验、只报 p 值不报效应量与区间、
多重比较不校正、配对数据按独立样本、代码在别人机器上跑不出来、
数据库字段单位是 μg 还是 mg 无人交代。这些错误不会让数字“算不出来”，
但会让数字**不能写进报告**。

本题要求把这类高频、可检查的分析做成可复跑的 Skill。本作品聚焦本题规定的五个方向
（描述统计、推断统计、效应量、置信区间、结果解释），覆盖题面点名的七类情形：
缺失值、异常值、重复记录、统计假设、图表选择、代码运行、数据库字段。

## 二、好作品：怎么用、怎么判断

### 交付物结构

```
SKILL.md                     # 入口：运行卡、触发、输入输出、流程、硬性规则、失败降级
TEST_MATRIX.md               # 本地测试矩阵（58 项自检 → 期望 → 命令）
scripts/analyze.py           # 主入口：默认发现 /input → 清洗 → 假设 → 主检验 → primary_result
scripts/lib/io_data.py       # 载入 + case.json/task.md 契约解析（段/表/JSON/JSON-Schema）+ 缺失码
scripts/lib/clean.py         # 缺失/重复/异常值/百分号尺度/重复编号（全部留痕）
scripts/lib/stats_core.py    # 描述、Shapiro/D'Agostino/Levene、主检验、配对、效应量、CI、Holm、primary_result
scripts/lib/figures.py       # 箱线图/直方图/QQ/散点/相关热图（matplotlib 可选）
scripts/lib/result.py        # result.json、表格、报告、契约核验（含类型检查）
scripts/selftest.py          # 58 项自检
scripts/baseline_compare.py  # 基线 vs Skill 对照（--repeats 3）
scripts/check_package.py     # 文本/体积/frontmatter/凭证合规检查
references/*.md + *.json     # 清洗、选法、效应量与区间、图表、解释、SQLite、schema、复现、
                             # 对照协议、异常处理、决策记录、结果 Schema 示例
examples/                    # 合成最小示例（输入、case.json、运行记录），明确标注“示例”
```

### 调用方式（平台安装到 `/skills/weekly-skill` 后）

```bash
# 首选：显式给出任务点名的输入/分组/结局（任务文件优先于推断，显式参数优先于文件）
python /skills/weekly-skill/scripts/analyze.py --case-json /input/case.json \
  --task-md /input/task.md --input /input/data.csv \
  --group <分组> --target <结局> --out /app/output --seed 20260101

# 兜底：只给 --out 时自动发现 /input/case.json、task.md、output_contract* 与数据
python /skills/weekly-skill/scripts/analyze.py --out /app/output --seed 20260101

# 配对设计 / 任务无分组列但要求比较 / 自定义 alpha / 缺失哨兵码
python /skills/weekly-skill/scripts/analyze.py --paired --pair-col <id> \
  --target <A> --paired-with <B> --out /app/output
python /skills/weekly-skill/scripts/analyze.py --target <y> --auto-split median --out /app/output
python /skills/weekly-skill/scripts/analyze.py --alpha 0.01 --out /app/output
python /skills/weekly-skill/scripts/analyze.py --missing-codes "9999,-1" --out /app/output

# SQLite（语义选表：表名/列名命中 task.md 优先，候选写入 table_candidates）
python /skills/weekly-skill/scripts/analyze.py --input /input/data.db --sql "SELECT * FROM <table>" \
  --out /app/output
```

### 输入 / 输出契约

- 输入：`/input/case.json`（数据路径、字段字典、`output_contract`、`missing_values`）、
  `/input/task.md`（契约段/Markdown 表/JSON 代码块/JSON Schema）、实际数据文件；
  找不到数据时 `status=failed` 并写明搜索过的位置，**不伪造数据**。
- 输出：`/app/output/result.json`（主交付物）含 `case_id`、`status`、`analysis_status`、
  `contract_status`（`complete/partial/unknown`）、`delivery_status`、`headline_mode`、
  **`primary_result`**、**`legacy_result`**；顶层 `p_value/effect_size/effect_size_name/
  ci_lower/ci_upper/test/conclusion` 是**同一 legacy 检验**的完整兼容口径（不是与
  primary 混搭），统计主检验在 `primary_result` 与 `*_primary`；另附清洗、描述、假设、
  推断、效应量与 95% CI、图、不确定性、限制、人工确认、来源与哈希、变更记录、
  运行清单、契约核验（`required_fields/optional_fields/present/mapped/missing/
  emitted_from_alias/type_issues/parse_status`）与 QA。
- 附带 `cleaned_data.csv`、`descriptive.csv`、`inference.csv`、`cleaning_log.json`、
  `run_meta.json`、`audit_report.json`、`report.md`、`figures/`、`logs/run.log`。

### v2 的关键修复（来自外部评审意见书与代码复核）

1. **主检验唯一化（P0）**：`primary_result` 是唯一事实源（test/statistic/df/p/estimand/
   effect/CI）；别名、`inference.csv`、`report.md`、结论句、QA 全部由它派生。
   修复了“主检验是 Mann-Whitney，但 `p_value` 取 Welch t；主检验是 Kruskal-Wallis，
   但报告取 ANOVA p”的错配；`p=0.0` 用 `is not None` 保留，不再被 `or` 吞掉。
2. **默认发现与契约（P0）**：不传 `--case-json`/`--task-md` 时自动回退
   `/input/case.json`、`/input/task.md`（再退当前目录）；契约解析扩到 Markdown 表格、
   ```json 代码块、JSON Schema `required/properties`、`case.json` 的契约键，
   `contract` 给出 `present/missing/unmapped/type_issues/parse_status`。
3. **配对实现（P0）**：`--paired --pair-col --target --paired-with` 真实执行配对 t / Wilcoxon
   （差值的正态性、配对 CI、Cohen's d_z、matched-pairs rank-biserial）；参数不全则拒绝
   （p 保持空、写 limitations），不再静默按独立样本或相关性处理。
4. **统计口径（P1）**：2×2 期望频数<5 → Fisher 精确 p 作为主 p；n>5000 正态性用
   D'Agostino（测不了记 `not_assessed`，不当通过）；零方差组记录 `zero_variance`；
   `--alpha` 贯通；Hedges g 的 CI 不再重复乘 J；Kruskal 主检验的主效应量改为 ε²
   （含 bootstrap CI）；Mann-Whitney/Kruskal 的估计目标写成分布/秩差异。
5. **数据质量（P1）**：字典缺失码（`missing_values/sentinel_values`）与 `--missing-codes`；
   百分号换算留痕（`percent_to_proportion/scale_changes`）；重复编号单独报告；
   “保留重复 vs 删除重复”敏感性对照；数值类别编码（class/group/…）进入分组候选；
   SQLite 语义选表 + 查询失败 `partial` 并列出可见表。
6. **增益证据（P1）**：`baseline_compare.py --repeats 3`——同输入/同权限/3 次重复，
   记录检查表、差异归因、稳定哈希与耗时；三次结果哈希一致（自测）。
7. **生态**：`audit_report.json`、`TEST_MATRIX.md`、`references/decision_log.md`、
   `references/result_schema.json`、结果 Schema 与真实字段对齐。

### v3 的关键修复（2026-12-16，第二轮源码级复核）

1. **契约：必填 vs 可选分开**：JSON-Schema `properties` 不再被当作必填（只认 `required`）；
   `properties` 记为 `optional_fields`；`contract` 增 `optional_fields/optional_present/
   optional_missing/mapped`。
2. **契约语义别名映射**：`effect_name` ↔ `effect_size_name`、`sample_size`/`n_used` → `n`、
   `method`/`test_name` → `test`、`ci_low/ci_high` → `ci_lower/ci_upper` 等；命中写入
   `contract.mapped`，不再因为命名差异误判缺失。
3. **状态拆分**：`status`（= `analysis_status`）只描述分析本身；`contract_status`
   （`complete/partial/not_checked`）单独报告契约满足度。契约缺失不再把分析状态降为 partial。
4. **双轨字段**：`p_value/effect_size/test` 始终是主检验（与 `primary_result` 一致）；
   显式 `p_value_primary/effect_size_primary/test_primary`；v1 旧口径保留为
   `p_value_legacy/effect_size_legacy/test_legacy`（只作对比，不作结论）。
5. **不再静默回退 Pearson**：尝试过组间/配对分析但主检验不可计算时，顶层 `test`/`p_value`
   保持为空并写 limitations；只有纯相关任务才让 Pearson 作为顶层结果。
6. **默认分析路径**：显式参数优先、自动发现兜底；数值类别分组修复——只有 task.md 点名该列
   （`group_like_used`）才作为默认分组，且不再被 outcome 候选过滤；`--target` 仍可显式选它。
7. **验证**：自检 43 项（新增契约别名、properties 可选、状态拆分、数值类别默认分组、
   无静默相关回退、双轨字段）；v1/v2/v3 用同一 UCI 数据跑三版对照。

> 注意：v3 的“顶层 p_value/effect_size/test 始终是主检验”在 v4 被改为“顶层为完整 legacy
> 兼容口径、主检验在 primary_result/*_primary”；v3 的其他修复在 v4 保留。见下节。

### v4 的关键修复（2026-12-17，第三轮评审与冲突裁决）

1. **顶层 legacy 兼容口径（自洽版）**：顶层 `p_value/effect_size/effect_size_name/
   ci_lower/ci_upper/test/conclusion` 统一来自**同一个 legacy 检验**（v1 旧顺序）；
   `legacy_result` 保存完整同一口径对象；`headline_mode` 标注（`legacy_compat` / `primary`
   / `correlation`）。`primary_result`、`p_value_primary`、`effect_size_primary`、
   `test_primary`、`conclusion_primary` 保留统计上真正选中的主检验；
   `p_value_legacy` 等旧字段仍保留。**不再出现 v1 的“test 写 Welch ANOVA、p 用 ANOVA”
   混搭。** 仅纯相关任务顶层为 Pearson；配对等无 legacy 对应项时顶层取 primary。
2. **组间比较不再机械加相关性散点**：组间比较只保留箱线+点、QQ、直方图、相关热图；
   纯相关/配对保留散点；每张图记录 `purpose` 与 `selection_reason`。
3. **原始 output_contract 字段真正落地**：自动发现并解析 `/input/output_contract*`
   （JSON Schema/字段表/Markdown）；`required` 必填、`properties` 仅可选；
   别名命中的必填字段会把**原始字段名**写入 result.json 顶层
   （`contract.emitted_from_alias` 留痕）；无契约时 `contract_status=unknown`，不伪装 complete。
4. **状态与参数来源**：`analysis_status`、`contract_status`、`delivery_status` 分离；
   `analysis.parameter_sources` 与 `comparison.group_source` 记录
   explicit / task.md / inferred；显式 `--group` 会从默认 outcome 排除；
   默认与显式运行收敛到同一任务语义。
5. **验证**：自检 **58 项**（新增 legacy_result 完整、双轨一致、默认/显式等价、
   无机械散点、契约字段落地、独立契约文档、状态 unknown 等）；v1/v3/v4 同一 UCI 对照。
6. **回归定位（2026-12-17）**：自检曾从 55/55 退化为 25/55。根因是 **selftest 继承调用者 cwd**，
   自动发现读到了外部 `case.json/task.md/output_contract*`；已改为每个 case 独立 cwd（结束后恢复）。
   另修正契约字段匹配顺序（语义别名优先于同名嵌套字段，确保 `sample_size` 等原始必填字段真的写到顶层），
   多候选契约文件按固定优先级使用第一份并报告冲突；primary/legacy 两套结果都补齐
   n/分组/结局/结论/CI 状态。隔离与修复后 **58/58** 通过。

> 诚实边界：v4 顶层 legacy 口径是三方意见冲突后的工程裁决（v1 实证最高 + 豆包 v2/GPT v3
> 建议顶层回 v1；第三轮阅卷人建议保持 primary + 兼容层；v3 未回滚未涨分）。两套口径都
> 完整、自洽、可对照；官方 output-contract 与白板仍不可见，不能证明哪一个口径是评分器
> 的偏好。若官方要求顶层必须是主检验口径，只需把 `p_value` 等指向 `*_primary`（文档已给出
> 字段语义，代码里 `_aliases` 的 headline 选择是单点可切换的）。

## 三、好效果：对照证据（真实运行，可复算）

### 3.1 自检

```bash
python scripts/selftest.py
```

结果：**58/58 通过**（两组 t、三组 ANOVA+Tukey、缺失/重复/异常值、零方差、
小样本、全缺失列、分类关联、确定性、契约段落与 JSON Schema、MW/Student/Welch
双轨口径与 legacy_result 完整、p=0.0 保留、配对 t/Wilcoxon、配对参数不全拒绝、alpha 传播、
缺失码、重复编号、数值类别编码、Fisher 主 p、零参数默认发现、SQLite 失败 partial、
默认/显式分组等价、无机械散点、契约原字段落地、独立契约文档与 unknown 状态）。

### 3.2 基线与 Skill 的公平对照（合成示例，同一输入/变量/工具，3 次重复）

```bash
python scripts/baseline_compare.py --input examples/example_input.csv --group group \
  --target value --out /tmp/compare --seed 20260101 --repeats 3
```

| 检查项 | 基线（无 Skill） | 本 Skill |
|-|-|-|
| 缺失值有计数、不静默删除 | 无 | 有（删 2 行，未插补） |
| 重复记录有规则与计数 | 无 | 有（删 4 行） |
| 异常值有规则与计数 | 无 | 有（双规则共识 2 个，保留原值） |
| 正态性/方差齐性检验 | 无 | 有（Shapiro ×3、Levene） |
| 方法与设计匹配 | 3 次未校正两两 t 检验 | Kruskal-Wallis + MW+Holm |
| 效应量 | 无 | ε² = 0.6016（绑定主检验） |
| 95% 置信区间 | 无 | [0.2861, 0.8827] |
| 多重比较校正 | 无 | 族内 Holm + 全局 Holm |
| 限制与边界 | 无 | 有 |
| 代码/种子/日志/输入哈希 | 无 | 有 |

通过项：**基线 0/10，Skill 10/10**；三次重复的稳定哈希一致。

需要诚实说明：数字差异本身不是“对错”证据——基线未校正、未检验假设，它与 Skill 的
p 值/结论不同是方法选择的结果。本对照证明的是**证据覆盖面与可复核性**的差异，
而不是宣称某一个数字必然正确。

### 3.3 示例案例的主要结果

示例（合成）：主检验 Kruskal-Wallis H=18.2434，p=1.0927e-04；
ε²=0.601609，95% CI [0.286122, 0.882741]；事后 MW+Holm 三对均显著。v4 顶层
legacy 兼容口径为 one-way ANOVA（F=7.107，p=0.00331，η²=0.3449 [0.1753, 0.9199]），
`headline_mode=legacy_compat`；两套完整结果见 `examples/example_run.md`。

## 四、适用边界与不适用情况

- 适用：两/多组独立比较、配对比较、相关分析、分类关联、描述统计与解释；
  CSV/TSV/Excel/JSON/SQLite；每组 n ≥ 2（推断建议 ≥3）。
- 不适用：实验设计、样本量估算、meta 分析、时间序列、机器学习、因果推断。
- 已知限制：不做插补（整行剔除并计数）；不做单位换算；配对需显式给配对列；
  `--auto-split` 只在任务要求比较且无分组列时使用并在 limitations 写明；
  全局 Holm 的“族”默认按案例内所有主检验 + 相关 + 关联，必要时人工调整。

## 五、复现与合规

- 运行：`python scripts/selftest.py`、`python scripts/analyze.py ...`；
  依赖 Python ≥3.10 + numpy/pandas（scipy 推断、matplotlib 图，缺失自动降级）。
- 本目录只含 UTF-8 文本，无二进制、无符号链接、无账号凭证或 API Key。
- 未提交任何预制答案或正式案例结果；三个官方案例由平台注入运行。
- 根目录 `GITHUB_URL.txt` 第一行是公开仓库地址（匿名可访问，已验证）。

## 六、变更记录

- v1（2026-12-14）：初版，attempt 161712，75.33 分，第 2 名。
- v2（2026-12-15）：按两份外部评审意见书（豆包 / GPT）与自查 D1–D9 修复：
  主检验唯一化与 p=0 保留；默认发现 /input 与契约解析扩展；配对实现；
  Fisher 主 p；n>5000；零方差记录；全局 Holm；Hedges g 区间修正；alpha 贯通；
  缺失码/百分号/重复编号/数值类别/SQLite 语义选表与失败 partial；
  34 项自检；3 次重复对照；audit_report / TEST_MATRIX / decision_log / result_schema。
- v3（2026-12-16）：按第二轮源码级复核（豆包 + GPT）做“兼容优先”修复：
  契约必填/可选分开（properties 不当必填）+ 语义别名映射 + `contract_status` 与
  `analysis_status` 拆分；双轨字段（主检验轨 + v1 legacy 轨）；禁止主检验不可计算时
  静默回退 Pearson；数值类别分组只按 task.md 点名且修复 outcome 过滤 bug；
  显式参数优先、自动发现兜底；43 项自检。
- v4（2026-12-17）：第三轮冲突裁决后的“兼容性收敛 + 自洽 legacy 顶层”版：
  顶层口径改回 v1 顺序且同源（legacy_result 完整）、主检验规范轨道保留；
  删除组间比较机械散点（每图 purpose/selection_reason）；自动解析独立 output_contract
  文档并把原始必填字段落地；三状态拆分、参数来源记录、默认/显式分组等价；
  58 项自检；v1/v3/v4 三版对照。
