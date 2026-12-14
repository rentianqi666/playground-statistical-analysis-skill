# SUBMISSION — 统计分析与结果解读 Skill

- 题目：`challenge-c0e1e220`（统计分析与结果解读）
- 作品：`rigorous-case-stats` —— 一个可在 Agent 中调用的统计分析与结果解读 Skill（纯文本资源）
- GitHub：<https://github.com/rentianqi666/playground-statistical-analysis-skill>
- 许可：未声明许可证即保留全部权利；本目录内容仅用于本题评审

---

## 一、好任务：它解决什么真实问题

科研人员拿到的数据往往不是干净的表：缺失被当成 0、整行删除却不报数、重复记录
让样本量虚增、异常值直接进均值、三组塞进两样本 t 检验、只报 p 值不报效应量与区间、
多重比较不校正、代码在别人机器上跑不出来、数据库字段单位是 μg 还是 mg 无人交代。
这些错误不会让数字“算不出来”，但会让数字**不能写进报告**。

本题要求把这类高频、可检查的分析做成可复跑的 Skill。本作品聚焦本题规定的五个方向
（描述统计、推断统计、效应量、置信区间、结果解释），并覆盖题面点名的七类情形：
缺失值、异常值、重复记录、统计假设、图表选择、代码运行、数据库字段。

## 二、好作品：怎么用、怎么判断

### 交付物结构

```
SKILL.md                     # 入口：用途、触发、输入输出、流程、硬性规则、失败降级
scripts/analyze.py           # 主入口：自动发现数据 → 清洗 → 假设检验 → 选择方法 → 结果组装
scripts/lib/io_data.py       # CSV/TSV/Excel/JSON/SQLite 载入；case.json/task.md 契约解析
scripts/lib/clean.py         # 缺失/重复/异常值/类型与单位规则（全部留痕）
scripts/lib/stats_core.py    # 描述统计、Shapiro/Levene、检验与效应量、区间、Holm 校正
scripts/lib/figures.py       # 箱线图/直方图/QQ/相关热图（matplotlib 可选）
scripts/lib/result.py        # result.json、整洁表格、人读报告、契约核验
scripts/selftest.py          # 15 项自检：7 类情形 + 确定性 + 契约
scripts/baseline_compare.py  # 基线 vs Skill 的公平对照工具
scripts/check_package.py     # 文本-only/体积/敏感信息/frontmatter 合规检查
references/*.md              # 清洗、选法、效应量与区间、图表、解释、数据库、输出 schema、
                             # 复现、对照协议、异常处理（10 份）
examples/                    # 合成最小示例（输入、case.json、运行记录），明确标注示例
```

### 调用方式（平台安装到 `/skills/weekly-skill` 后）

```bash
# 标准入口：读 /input/case.json + task.md，自动找数据
cd /skills/weekly-skill && python scripts/analyze.py \
  --case-json /input/case.json --task-md /input/task.md \
  --out /app/output --seed 20260101

# 变量由任务指定时（最稳）
python /skills/weekly-skill/scripts/analyze.py --input /input/data.csv \
  --group <分组变量> --target <结局变量> --out /app/output --seed 20260101

# SQLite
python /skills/weekly-skill/scripts/analyze.py --input /input/data.db \
  --sql "SELECT * FROM <table>" --out /app/output --seed 20260101
```

### 输入 / 输出契约

- 输入：`/input/case.json`（数据路径、字段字典、`output_contract`）、`/input/task.md`、
  实际数据文件；找不到数据时 `status=failed` 并写明搜索过的位置，**不伪造数据**。
- 输出：`/app/output/result.json` 是主交付物，固定含 `case_id`、`status`
  （`complete/partial/failed`）与常用别名（`n/mean/sd/median/p_value/effect_size/
  effect_size_name/ci_lower/ci_upper/test/conclusion`），并完整记录：
  清洗计数、描述统计、假设检验、推断结果、效应量与 95% CI、图、不确定性、
  限制、人工确认点、来源与哈希、变更记录、运行清单、契约核验。
- 附带 `cleaned_data.csv`、`descriptive.csv`、`inference.csv`、`cleaning_log.json`、
  `run_meta.json`、`report.md`、`figures/`、`logs/run.log`，供逐项复核。

### 关键设计（对应题面要求的“新增价值”）

1. **自动选法而非套用**：先 Shapiro-Wilk（分组）+ Levene，再按设计与分布选主检验；
   k≥3 一律不用两样本 t 检验；参数与非参数结果并列，不因不显著反复换方法。
2. **效应量与区间绑定结论**：Hedges' g / 均值差 / η²（bootstrap 区间）/ rank-biserial /
   Cramér's V / Fisher-z；区间解释明确写成“参数估计精度”，不是个体范围。
3. **单位不明就追问**：字段名或字典里没有单位时，写入 `uncertainty.units_ambiguous` 与
   `human_confirmation`，**不做任何默认换算**（避免 μg/mg 混用）。
4. **诚实的失败**：缺依赖、小样本、零方差、全缺失、数据库失败，分别降级并留原因；
   `status` 至少 `partial`，绝不静默。

## 三、好效果：对照证据（真实运行，可复算）

### 3.1 自检

```bash
python scripts/selftest.py
```

结果：**15/15 通过**（两组 t、三组 ANOVA+Tukey、缺失/重复/异常值、零方差、
小样本、全缺失列、分类关联、两次运行一致性、task.md 契约解析与核验）。

### 3.2 基线与 Skill 的公平对照（合成示例数据，同一输入/变量/工具）

```bash
python scripts/baseline_compare.py \
  --input examples/example_input.csv --group group --target value \
  --out /tmp/compare --seed 20260101
```

| 检查项 | 基线（无 Skill） | 本 Skill |
|-|-|-|
| 缺失值有计数、不静默删除 | 无 | 有（删 2 行，未插补） |
| 重复记录有规则与计数 | 无 | 有（删 4 行） |
| 异常值有规则与计数 | 无 | 有（IQR+MAD 标记 2 个，保留原值） |
| 正态性/方差齐性检验 | 无 | 有（Shapiro ×3、Levene） |
| 方法与设计匹配 | 3 次未校正两两 t 检验 | Kruskal-Wallis + MW+Holm |
| 效应量 | 无 | η²=0.3449 |
| 95% 置信区间 | 无 | [0.1753, 0.9199] |
| 多重比较校正 | 无 | Holm（按 MW p） |
| 限制与边界 | 无 | 有 |
| 代码/种子/日志/输入哈希 | 无 | 有 |

通过项：**基线 0/10，Skill 10/10**。两组原始输出都保存在对照目录
（`baseline_raw.json`、`comparison.json`），可逐条复核。

需要诚实说明：数字差异本身不是“对错”证据——基线未校正、未检验假设，它的 p 值
（0.00068 / 0.00589 / 0.746）与 Skill 的校正结果（MW+Holm：0.00037 / 0.00605 /
0.01564）不同是方法选择的结果。本对照要证明的是**证据覆盖面与可复核性**的差异，
而不是宣称某一个数字必然正确。

### 3.3 确定性

同一输入、同一 seed 两次运行，`result.json` 除时间戳/命令行外逐字节一致
（selftest 已覆盖）。图示坐标、抖动与 bootstrap 均用固定种子。

## 四、适用边界与不适用情况

- 适用：两/多组独立比较、配对比较、相关分析、分类关联、描述统计与解释；
  数据格式 CSV/TSV/Excel/JSON/SQLite；样本量 ≥ 每组 2（推断建议 ≥3）。
- 不适用：实验设计、样本量估算、meta 分析、时间序列建模、机器学习预测、因果推断。
- 已知限制：不做插补（整行剔除并计数）；不做单位换算；配对设计需显式给出配对列；
  多重比较的“族”默认按“同一案例内”划分，必要时人工调整。

## 五、复现与合规

- 环境中可直接运行：`python scripts/selftest.py`、`python scripts/analyze.py ...`；
  依赖 Python ≥3.10 + numpy/pandas（scipy 用于推断、matplotlib 用于图，缺失时自动降级）。
- 本目录仅含 UTF-8 文本，无二进制文档、无符号链接；不含任何账号凭证或 API Key。
- 提交包根目录的 `GITHUB_URL.txt` 第一行是本作品的公开仓库地址。
- 未提交任何预制答案或正式案例结果；三个官方案例由平台注入运行。

## 六、变更记录

- 2026-12-14：初版；通过 15 项自检；在合成示例上完成基线与 Skill 的对照；
  修复 scipy 1.18 API 差异（`f_oneway` 无 df 属性）、Holm 校正基准（按 MW p）、
  全缺失列状态、图路径可移植性等问题。
