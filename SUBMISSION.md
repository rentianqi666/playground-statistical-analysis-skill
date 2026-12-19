# 提交说明：rigorous-case-stats v5

## 好任务

`challenge-c0e1e220` 的固定科研案例要求的不只是“算出一个 p 值”。它要求把带缺失、重复、异常值、单位与数据库字段的数据真正处理到可统计状态，说明方法假设与设计结构，报告效应量和置信区间，保留可复核证据，并按每个案例动态的 `output_contract` 交付 `result.json`。现实中，很多工具的报告缺少清洗口径、假设检查、效应量区间和可复算路径；一个只在作者机器上跑过一次的脚本不足以支撑科研结论。

我们选择的真实问题是：**让统计 Agent 先说明“将如何分析”，再实际计算，最后由一个独立进程从原始文件复算并核验证据，而不是让 p 值反过来决定方法。**

## 好作品

### 使用方式

Skill 安装在 `/skills/weekly-skill`，默认读取 `/input/case.json`、`task.md` 和真实材料，最终写到 `/app/output`：

1. `python /skills/weekly-skill/scripts/prepare_case.py --work /app/work`
   - 自动发现真实数据（CSV/TSV/`.data`/Excel/JSON/只读 SQLite）、数据字典和显式 `output_contract`；
   - 识别无表头/表头、跳过 notes/readme/provenance 表选 SQLite 数据表、解析字典单位与显式缺失编码；
   - 写出 `bootstrap.json`、`data_snapshot.csv` 和计划模板。**若表头或 SQLite 选表有歧义，计划中必须显式解决，执行器不会静默猜。**
2. Agent 阅读 bootstrap、任务和诊断，写 `/app/work/analysis_plan.json`：
   - 每道题的变量、方法、alpha/CI、预声明 fallback、重复/缺失策略；
   - 方法由任务/设计决定，不能在看到 p 值后更换；
   - 只有 `alpha=0.05` 与 95% CI（本版本明确边界）；
   - 无方法就不能推断，返回 `blocked` 而不是自动凑检验。
3. `python /skills/weekly-skill/scripts/run_case.py --work /app/work --output /app/output`
   - **默认自动调用独立验证器**；写出 `result.json`、`report.md`、清洗/原始快照、描述统计、图表（带选择理由/sha256）、`run.json`、`verification.json`。
4. `python /skills/weekly-skill/scripts/verify_output.py --work /app/work --output /app/output` 可重复执行，作为最终门控。

### 关键能力

- 输入：无表头 `.data`、带表头 CSV、文本字典、只读 SQLite（notes 表不误选）、Excel/JSON、显式缺失码；缺失不插补，重复默认保留并报告，离群值只标记不删除。
- 统计：两独立组 t/Welch/Mann-Whitney；多组 ANOVA/Welch ANOVA/Kruskal；Pearson/Spearman；配对 t/Wilcoxon；卡方/Fisher（2×2）；与检验匹配的效应量和 95% CI；组内 posthoc 和跨问题 Holm/BH。
- Agent 计划：fallback 只能按预声明条件和诊断触发；没有声明的条件失败则 `blocked`，不偷换方法。
- 动态合同：从 case 顶层/嵌套字段、路径引用或显式 `output-contract*` 文件发现；支持 JSON Schema、fields、required/optional 列表、JSON 字符串、Markdown/文本表、无扩展名文件、中英文字段、类型感知取值与嵌套对象/数组。计算字段由脚本回填，Agent 的 `contract_values` 仅限非计算叙述/产物字段，计算字段会被拒绝。
- 独立验证：验证器不导入分析器的统计执行模块；它从原始文件重新读入并用独立 scipy/numpy 公式复算 p、统计量、df、效应量、CI、posthoc 成对效应/CI、多重校正、n/缺失/重复行账；校验计划→fallback 链、合同根层/嵌套必填与类型、输出文件、报告结论和严格 JSON。
- 诚实状态：`analysis_status`、`contract_status`、`verification_status` 与根 `status` 分离；缺合同/缺方法/歧义输入/未支持方法不会被包装成成功。
- 公开示例：`examples/minimal_demo/` 提供合成输入、计划、调用和标为 `_illustrative` 的输出摘录（不是正式案例答案）。

### 适用边界

本版本只支持 alpha=0.05/95% CI、2×2 Fisher、独立组/配对/相关/分类和描述统计；不做缺失插补、混合/纵向/生存模型、等价性检验、因果推断或任意合同语义猜测。合同字段超出语义映射时保留缺失原因或由 Agent 提供非计算叙述字段；不会伪造数字。

## 好效果

本作品没有把“更高分”写成无依据的自述；提交前做了可复现的本地 P0 回归（详见 `TEST_MATRIX.md`）：

- 公开 UCI 原始快照（非固定隐藏案例）：
  - 无表头 Iris `.data` 150×5、Wine `.data` 178×14，SQLite（notes 1000 行 + observations 150 行）均选出正确数据；表头策略、选表原因、来源 SHA-256 和单位证据均落盘；
  - 本地合同为测试合同（不是官方合同），四个输入回归的 `verification_status` 均为 `passed`，分别通过 51/51、51/51、52/52、51/51 项独立检查。
- 合成边界回归：
  - 缺失码（case 字段与字典文本）、显式重复排除、fallback 链（包括修掉一个 fallback 选择 bug）、跨问题 Holm、最小示例均通过；
  - 方法覆盖 Student/Welch t、ANOVA/Welch ANOVA/Kruskal、Mann-Whitney、Pearson/Spearman、paired t/Wilcoxon、chi-square/Fisher；验证器与执行器数值一致；
  - 合同形态覆盖 list、fields、properties-only、required_fields、plain map、JSON 字符串、独立 JSON、Markdown 表、无扩展名、中文字段、类型感知效应量、嵌套 `primary_result`/`results[]`/`data_quality`。
- 负例：
  - 无计划/无方法会被阻断；合同缺必填/类型错会被判失败；
  - 修改 p、CI、n、合同必填、报告结论会被验证器判 `failed`（本地篡改测试全部拦截）；
  - 嵌套缺必填也会被独立验证器抓住。
- 包内自检：`scripts/selftest.py` 在无 UCI 文件、纯合成数据上通过 **19/19** 项检查（prepare/run/verify、表头/无表头、SQLite 选表、缺失码、合同解析/中文/嵌套、无方法阻断、篡改、fallback、端到端 demo）。
- 复跑方式：`python /skills/weekly-skill/scripts/selftest.py`；真实案例的验证证据在每个案例的 `verification.json` 与 `result.json.verification` 中。 
- 平台固定案例的正式评分由平台产生；本提交不伪造、不预置平台分数，也不提交固定案例的预制答案。

### 本次架构改动的重点

- 不再依赖旧的“自动换方法”分析流程：方法必须由 Agent 预声明，fallback 只按条件触发；
- 分析器与验证器分离：验证器独立读原文件、独立重算，避免“自己验证自己的结果”；
- 输入适配从“只接受干净 CSV”扩展到真实研究材料的常见形态：无表头 `.data`、只读 SQLite 选表、显式缺失码、数据字典单位；
- 动态合同从“固定字段”扩展到多形态、中英文、类型感知与嵌套结构，并且诚实区分 complete/partial/unverified；
- 证据从“一个 result.json”扩展为原始快照、清洗表、计划副本、报告、图表索引、运行环境、合同报告、验证检查与严格 JSON。

GitHub：https://github.com/rentianqi666/playground-statistical-analysis-skill
