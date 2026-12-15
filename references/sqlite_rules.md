# 数据库数据规则（SQLite）

数据库与 CSV 的差别在“字段口径”：类型、单位、NULL 的含义、表之间是否重复，
以及**选哪张表**。

## 连接与查询

- 只读连接：`sqlite3.connect("file:<path>?mode=ro", uri=True)`，绝不写库；
- 枚举 `sqlite_master` 中的 table/view，记录每张表的列名、声明类型、主键与行数；
- **未给 SQL 时**：先按 task.md 语义选择（表名/列名 token 出现在任务文本中得分最高），
  得分相同或都为 0 才退回“行数最多的表”；
  `data.source.table_selection` 记录 `semantic_match` 或 `largest_table`，
  `table_candidates` 记录每张表的行数与语义得分——**不静默盲选最大表**；
- 给 `--sql` 时按给定查询执行，SQL 原文写入 `data.source.queries`。

## 字段语义

- 声明类型（TEXT/REAL/INTEGER）不是实际内容：数值可能以 TEXT 存储
  （`"12.5"`、`"12.5 mg/L"`），按 `data_rules.md` 转换并记录失败；
- TEXT 里的 `NULL`、空串、`"NA"` 按缺失处理；字典中的缺失码（如 `9999`）也适用；
- 单位通常在列名或文档里；字典缺失 → `uncertainty.units_ambiguous` 与 `human_confirmation`；
- 多表 JOIN 的重复：先按完全相同行去重并计数；语义重复（同一对象多行）需人工确认。

## 失败处理

| 情形 | 行为 |
|-|-|
| SQL 语法错误 / 表不存在 | **`status=partial`**；`data.source.tables` 列出所有可见表（名、行数、列、类型、主键）；错误原文写入 `limitations` 与 `reason`；**不伪造数据** |
| 查询返回 0 行 | 记录空结果，`status=partial`，不伪造 |
| 列全为 NULL | 跳过该列并记录 |
| 数据库文件损坏/加密 | 尝试列表失败时写明错误；无法分析 → `failed` |
| 多张表 | 语义匹配优先；候选与得分写入 `table_candidates` |

SQLite 失败路径的实现：`scripts/analyze.py::_write_sqlite_partial`。
