# 决策记录（为什么这样做）

每条记录：决策 / 理由 / 代价与回退。评审可据此判断是否同意这些口径。

| # | 决策 | 理由 | 代价 / 回退 |
|-|-|-|-|
| D-01 | 交付形态为纯文本 Skill（SKILL.md + 脚本 + 文档） | 题面明确只收文本、平台安装到 `/skills/weekly-skill` | 无 |
| D-02 | 缺失值整行剔除并逐列计数，不插补 | 题面禁止把缺失当 0、禁止插补源值 | 样本量下降；`cleaning.dropped_rows` 可复核 |
| D-03 | 完全重复行默认去重（首行保留），同时报告重复编号与“保留重复”敏感性 | 题面点名“重复记录没有去重”是典型错误；但同编号可能是重复测量 | 若任务要求保留测量重复，可按 `human_confirmation` 重跑 |
| D-04 | 异常值双规则标记（IQR 1.5×、MAD |z|>3.5），保留原值，只对“双规则共识”给剔除版 | 避免为了好看删数据；两种规则分别计数 | 剔除版只作敏感性，不替代主分析 |
| D-05 | 正常性先检验：Shapiro（3≤n≤5000），n>5000 用 D'Agostino；测不了记 not_assessed 并按非正态选法 | 不把“没拒绝”写成“证明正态”；大样本不默认通过 | 大样本可能更保守，同时并列参数结果 |
| D-06 | 方差齐性用 Levene（median）；齐 → Student，不齐 → Welch | 教材与常见规范做法 | 小样本 Levene 功效低，已并列两检验 |
| D-07 | 非正态时：小样本主检验用 Mann-Whitney，n≥30 用 Welch 并并列 MW | 平衡稳健性与可解释性；不反复换方法凑显著 | 大样本用 CLT 近似已在 `primary_test` 写明 |
| D-08 | 多组：ANOVA+Tukey / Welch ANOVA+两两 Welch / Kruskal-Wallis+两两 MW（Holm） | 三组及以上不得套两样本 t；参数与非参数并列 | 事后 p 的基准随主检验不同，`holm_basis` 明确写出 |
| D-09 | Mann-Whitney/Kruskal 的估计目标是分布/秩差异；形状相近才谈中位数 | 避免把 MW 当“中位数检验”的常见误读 | 解释更保守，但 `estimand` 写明 |
| D-10 | 效应量绑定主检验：t→Hedges g（CI 不重复乘 J）、MW/Wilcoxon→rank-biserial、ANOVA→η²、Kruskal→ε²、配对 t→d_z | 防止“主检验是 MW，报告却给 Hedges g”，保持估计目标一致 | 报告字段 `effect_size_primary` 明确标注 |
| D-11 | 多重比较两层：族内 Holm + 全案例全局 Holm（`p_global_holm`） | 跨 outcome 的族错误率需要控制 | 更保守；两个层次的值都保留 |
| D-12 | 配对设计显式 `--paired --pair-col --target --paired-with`；参数不全就拒绝（p 为空） | 配对按独立样本是方法错配；静默忽略参数不可接受 | 不退回独立/相关，需按 limitations 修正参数 |
| D-13 | 2×2 期望频数 <5 → Fisher 精确 p 作为主 p（`primary_test/primary_p` 改写） | 卡方近似不可靠 | 同时保留 Pearson/Yates 与 odds ratio |
| D-14 | 零方差组写入 `zero_variance`；全组常数 → 整体 not_computable | 避免除零/无意义检验 | 只给描述统计与限制 |
| D-15 | 缺失码按字典（`missing_values`/`sentinel_values` 等）与 `--missing-codes`，不全局猜 `9999` | 哨兵码可能是真实测量值 | 未声明时不替换；记录用过的码 |
| D-16 | 百分号字符串换算为比例并留痕（`percent_to_proportion`/`scale_changes`） | 保证单位尺度一致；25% → 0.25 | 若任务期望百分数，按记录重跑或人工确认 |
| D-17 | SQLite 表选择先语义匹配（表/列名出现在 task.md），再退回最大表；候选写入 `table_candidates` | “最大表”不一定是正确表 | 多候选时由 `human_confirmation` 复核 |
| D-18 | 数值型类别编码（class/group/…，2–12 水平）进入分组候选 | Wine class=1/2/3 等不能当连续变量 | 仅在列名语义与水平数都满足时加入 |
| D-19 | 主检验唯一化：`primary_result` 为唯一事实源；别名/报告/CSV 全部派生 | 修复“主检验 MW、别名却取 Welch p”的错配；p=0 用 `is not None` 保留 | QA 有两项一致性检查；改回旧逻辑会触发 QA 失败 |
| D-20 | 固定 seed + 显式 `--alpha`，写进 run_manifest 与结论措辞 | 可复算与可审计 | 重复运行产物一致（自检覆盖） |
| D-21 | 结论措辞：区分统计显著/实际意义；不作因果或“证明有效” | 题面明确要求 | 结论由 `primary_result` 生成，措辞模板见 interpretation.md |
| D-22 | 对照协议：同输入/同权限、3 次重复、差异归因；基线不是故意做差 | 使用增益要可验证 | 只加文本与工具，不预制正式案例答案 |
| D-23 | 不提交预制答案、不编造缺失数据；失败写 `partial/failed` + 原因 | 题面硬约束与诚实性 | `status` 可能不是 complete，但可信 |
| D-24 | 契约必填只认 `required` / contract 对象 / 关键词段落；JSON-Schema `properties` 记为 `optional_fields` | `properties` 是字段定义，不是必填声明；把定义当必填会凭空制造缺失项 | 必填集合准确；`optional_present/optional_missing` 仍可查 |
| D-25 | 契约字段做语义别名匹配（`effect_name` ↔ `effect_size_name` 等），命中记入 `contract.mapped` | 命名差异不等于字段缺失 | 不再因别名把 `contract_status` 误判为 partial |
| D-26 | `analysis_status` 与 `contract_status` 分开；契约缺失只降 `contract_status` 并写 limitations | 单一 status 混合两种语义会误导 | 分析是否有效看 `analysis_status`，交付是否齐看 `contract_status` |
| D-27 | 顶层 `p_value/effect_size/test` 保持主检验一致；v1 旧口径放 `*_legacy` 仅作对比 | 兼容不能以破坏统计一致性为代价 | 读取旧字段者仍可对照，但不把旧 p 当结论 |
| D-28 | 主检验不可计算时顶层 p/test 留空；禁止静默回退 Pearson（只有纯相关任务才让相关作顶层结果） | 相关性不是组间/配对问题的答案 | 任务要求与顶层 `test` 不再错配 |
| D-29 | 数值类别分组只在 task.md 点名该列时默认生效（`group_like_used`）；显式 `--group` 最高优先；修复被 outcome 过滤的 bug | 不能仅凭 dtype/唯一值猜角色 | Wine-like 默认路径可复现按 class 分组；无关数值编码列不被误用 |
| D-30 | 显式参数优先、自动发现只做兜底；找不到时报错并列出搜索位置 | 降低 Agent 选择不同运行路径的概率 | 输入来源写入 `sources.input_discovery` |

> 版本记录：v1（2026-12-14，attempt 161712，75.33 分）→ v2（2026-12-15）：
> 修复主检验/别名错配与 p=0 丢失；默认发现 `/input/case.json`、`task.md`；契约解析扩到
> JSON Schema/代码块/表格；配对实现；Fisher 主 p；n>5000；零方差记录；全局 Holm；
> Hedges g 区间修正；缺失码按字典；百分号尺度留痕；重复编号；数值类别编码；
> SQLite 语义选表与失败 partial；3 次重复对照；audit_report。
> → v3（2026-12-16）：契约必填/可选拆分 + 别名映射 + 状态拆分；双轨字段；
> 禁止静默回退 Pearson；数值类别分组按任务点名并修复过滤 bug；显式参数优先；
> 自检 43 项；v1/v2/v3 三版对照。
