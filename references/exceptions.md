# 异常情形与人工确认清单

## 数据侧

| 情形 | 处置 | 记录位置 |
|-|-|-|
| 文件找不到 / 格式不支持 | `status=failed`，列出搜索路径 | `limitations`、`sources.discovery_notes` |
| 编码乱码 | 依次尝试 utf-8/utf-8-sig/gbk/gb18030/latin-1 | `data.source.loader` |
| 分隔符不明 | 自动嗅探，列数为 1 时退回 tab | 载入日志 |
| 数值列混入文本 | 解析失败置缺失并计数 | `cleaning.coercion` |
| 缺失码（字典/命令行） | 按列替换并计数；未声明不猜 | `cleaning.na_tokens` |
| 单位混用（μg/mg） | 不换算，列入待确认 | `uncertainty.units_ambiguous` |
| 百分号换算 | 记录原值口径、目标尺度、条数 | `cleaning.coercion.scale_changes` |
| 全列缺失 | 跳过该列；`status=partial` | `limitations` |
| 重复编号（同一 id 多行） | 单独报告，人工确认是否重复测量 | `cleaning.duplicates.duplicate_ids` |

## 统计侧

| 情形 | 处置 |
|-|-|
| 组内 n<3 | 不做正态性/推断，`not_computable` |
| 组内方差为 0 | 记录 `zero_variance.groups`；全组常数 → 整体 `not_computable` |
| n>5000 | 正态性用 D'Agostino；测不了 → `not_assessed`（按非正态参与选法） |
| 期望频数 <5（2×2） | Fisher 精确 p 作为主 p（`primary_test/primary_p` 改写） |
| 期望频数 <5（r×c） | 注明卡方近似不可靠 |
| 多重比较多 | 族内 Holm + 全案例全局 Holm，全部报告，不隐藏 |
| 未通过假设 | 主检验降级 + 参数结果并列，不隐藏 |
| 样本量过小 | `status=partial`，只作参考 |
| 配对参数不全/列缺失 | 拒绝配对并写 limitations，`p_value` 保持空（不退回独立/相关） |
| 配对键重复 | 保留首行、计数、列入人工确认 |

## 数据库

| 情形 | 处置 |
|-|-|
| 多张表候选 | 先按 task.md 语义匹配（表名/列名命中），再退回最大表；候选写入 `table_candidates` |
| 查询/读取失败 | `status=partial`，列出可见表、列、SQL、错误原文（不伪造） |
| 字段类型为 TEXT 的数值 | 走字符串数值转换并记录失败 |
| JOIN 产生重复 | 按完全相同行去重并计数；语义重复需人工确认 |

## 必须人工确认的环节

1. 变量的**单位与量纲**（μg / mg / % / 比例）；
2. 缺失机制（MCAR/MAR/MNAR）是否影响结论；
3. 重复记录是“录入重复”还是“真实重复测量”（看 `duplicate_ids`）；
4. 配对关系（同一受试者/批次）与配对键唯一性；
5. 多重比较“族”的划分是否符合学科惯例（全局族 vs 子族）；
6. 效应量阈值的学科适用性；
7. 数据库 JOIN 产生的重复行是否应先聚合；
8. 分析者构造的分组（`--auto-split`）、异常值剔除、缺失码口径是否被任务认可。

## 诚实状态约定

- `complete`：要求的计算都完成、假设检验充分、无未解决歧义；
- `partial`：核心结果可交付，但存在缺依赖/小样本/歧义/失败子项（逐条列明）；
- `failed`：没有可交付的数字（如无数据），只说明原因与下一步。
