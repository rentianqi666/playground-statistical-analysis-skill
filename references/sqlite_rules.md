# 数据库数据规则（SQLite）

数据库与 CSV 的差别在“字段口径”：类型、单位、NULL 的含义、表之间是否重复。

## 连接与查询

- 只读连接：`sqlite3.connect("file:<path>?mode=ro", uri=True)`，绝不写库；
- 自动枚举 `sqlite_master` 中的 table/view，记录每张表的列名、声明类型、主键与行数；
- 未给 SQL 时，默认取行数最多的表（记录 `source=largest_table`）；
  给 `--sql` 时按给定查询执行，SQL 原文与耗时写入 `data.source.queries`；
- 查询结果转 DataFrame 后，走与 CSV 相同的清洗与统计流程。

## 字段语义

- SQLite 的声明类型（TEXT/REAL/INTEGER）不等于实际内容：
  数值可能以 TEXT 存储（`"12.5"`、`"12.5 mg/L"`），按 `data_rules.md`
  的解析规则转换并记录失败；
- TEXT 里的 `NULL`、空串、`"NA"` 都按缺失处理；
- 单位通常不在列名而在文档/表注释里：字典缺失时列入
  `uncertainty.units_ambiguous` 与 `human_confirmation`；
- 多表关联导致的重复行：如果查询产生重复，按“完全相同行”去重并计数；
  若重复来自 JOIN 语义，需人工确认是否应先去重再连接。

## 失败处理

| 情形 | 行为 |
|-|-|
| 表不存在 / SQL 语法错误 | 捕获异常原文，记录 SQL 与可用表清单，`status=partial` |
| 查询返回 0 行 | 不伪造结果；记录空结果并 `status=partial` |
| 列全为 NULL | 跳过该列，记录 |
| 数据库文件损坏/加密 | `status=failed`，写明错误 |

