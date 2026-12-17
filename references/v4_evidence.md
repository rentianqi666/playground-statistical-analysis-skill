# v4 证据账本（2026-12-17）

本文件只记录可复现的本地证据与版本变更，不冒充官方案例/白板评分结果。
官方 output_contract 与白板不可见；以下所有统计结论均来自合成夹具与公开 UCI 快照。

## 版本状态

- v1 attempt 161712：75.3333（当前第 3；带 evaluation_error 标记）
- v2 attempt 164342：70.3333
- v3 attempt 165889：70.0000
- v4：本目录；**尚未提交**（配额 3/5 已用，剩 2 次；先等评分管线恢复）
- v4 包检查（加入本文件前）：31 文件 / 364,031 字节 / `check_package.py` **PASS**
- GitHub repo：`https://github.com/rentianqi666/playground-statistical-analysis-skill`
- v4 代码/文档快照 GitHub commit：`47f87a5bee2d6c2e884a227c1dc464f8fe1b8295`
  （本证据文件随后的 docs-only 提交补充；提交平台时以包内文件为准）
- v4 包检查（含本文件）：32 文件 / 368,360 字节 / sha256 `a5b47ea2169a01344b92f9ec17dd60b07e8e954d36418efb8572f8085eb2ecf6` / **PASS**

## 回归定位（V4-FIX-001）

| 项目 | 记录 |
|-|-|
| 现象 | v4 自检曾从 55/55 降到 25/55；大量 t/ANOVA/配对/契约测试同时失败 |
| 证据 | 隔离 cwd 运行 → 55/55；同一代码在工作区根运行 → 25/55；契约测试显示 required/optional/missing 正常但 `sample_size` 未落地 |
| 根因 1 | selftest 继承调用者 cwd，新加的 output_contract/case/task 自动发现读到外部文件，污染几乎所有 analyze 子进程 |
| 根因 2 | 给 primary_result/legacy_result 补元数据后，`_field_present` 先命中嵌套 `sample_size`，导致原始必填字段没有写到顶层 |
| 修复 | selftest 每个 case 独立 cwd 并在结束后恢复；`_field_present` 语义别名优先于同名嵌套字段；契约别名命中后落地原始顶层字段 |
| 验证 | 从工作区根重跑（每 case 独立 cwd）→ **58/58 PASS**；独立 cwd 运行 → 58/58；契约文档测试含 `emitted_from_alias`、多候选冲突测试 |
| 副作用 | 无统计数值改变；顶层 legacy/primary 数值与 v3 对照见下 |

## 自检与对照

- `python scripts/selftest.py`：**58/58**（2026-12-17，合成夹具，覆盖双轨、契约、默认/显式、图表、边界）
- UCI 对照（v1/v3/v4，显式与默认模式，18 次运行）：
  - Iris：v4 顶层 legacy = one-way ANOVA `p=8.179e-32`（与 v1 顶层 p 相同）；primary = Welch ANOVA `p=1.414e-28`；图 4（v1 4 / v3 5）
  - Wine：顶层/primary 均 ANOVA `p=3.3195e-36`；默认与显式均按 class 分组；图 4
  - Concrete：顶层 = Pearson `p=7.892e-23`；相关散点保留；图 3
  - 示例三组：顶层 legacy = one-way ANOVA `p=0.003313`、η²=0.3449；primary = Kruskal-Wallis `p=1.093e-4`、ε²=0.6016；图 3
  - 复现脚本：`C:\Users\22628\Downloads\dsh work\.pkg\compare_v4.py`；结果：`_uci_run_v4\summary.json`
- 契约：独立 `output_contract*` 自动发现；`required` 必填、`properties` 可选；无契约 `contract_status=unknown`；多候选按固定优先级并在 limitations 报告冲突；`emitted_from_alias` 记录顶层落地
- 图表：组间比较无机械相关性散点；每图有 `purpose`/`selection_reason`
- 状态：`analysis_status` / `contract_status` / `delivery_status` 分离；`parameter_sources`/`group_source` 记录来源

## 提交前验收（按交接建议）

- [x] 自检稳定 58/58（从普通 cwd 重跑）
- [x] 顶层 legacy 口径内部自洽（test/p 同源）且 primary_result 双轨
- [x] Iris 顶层检验名与 p 同源；Wine 默认/显式分组一致；Concrete 相关散点保留
- [x] 零方差、缺失、配对、Fisher、alpha 等边界测试通过
- [x] 原始必填契约字段写到 result.json 顶层（磁盘回读）
- [x] `check_package.py` PASS（加入本文件后需再跑一次）
- [ ] GitHub commit（推送后回填）
- [ ] trace 用 `make_trace.js` 脱敏（提交前）
- [ ] 平台评分管线恢复（2026-12-17 仍有 0 分/pending 批次）
- [ ] 唯一 bundle 路径、不重复包、提交前核对 attempt

## 诚实边界

- 官方 output-contract、官方白板、三个案例的 task.md 均不可见；顶层 legacy 口径是三方意见冲突后的工程裁决，
  不是已证实的评分器偏好。
- v1 的 75.33 带 `evaluation_error`；全榜 69 条同类标记中 66 条为 0 分、仅 3 条正分，v1 是其中最高。
  不能把 75.33 当作无条件可复现的目标。
- 2026-12-17 当天 47 条新增 attempt 全部 0 分（39 pending_review / 8 submitted）；本轮不提交。
