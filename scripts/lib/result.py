"""Assemble result.json, tidy tables and the human-readable report; verify the output contract."""

from __future__ import annotations

import json
import os
from typing import Any

import pandas as pd

from . import util

ALIAS_FIELDS = ("n", "mean", "sd", "median", "p_value", "effect_size", "ci_lower", "ci_upper", "test")


def contract_check(result: dict[str, Any], required_fields: list[str]) -> dict[str, Any]:
    present: list[dict[str, Any]] = []
    missing: list[str] = []
    for field in required_fields:
        if field in result:
            present.append({"field": field, "location": "top_level", "value_present": result[field] is not None})
        else:
            nested = _find_nested(result, field)
            if nested is not None:
                present.append({"field": field, "location": nested, "value_present": True})
            else:
                missing.append(field)
    return {
        "required_fields": required_fields,
        "present": present,
        "missing": missing,
        "coverage": (round(len(present) / len(required_fields), 4) if required_fields else None),
        "note": "Fields come from task.md's output contract section and --contract-fields; "
                "a field that cannot be computed is listed in missing and in limitations, never invented.",
    }


def _find_nested(node: Any, field: str, path: str = "") -> str | None:
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else str(key)
            if key == field:
                return here
            found = _find_nested(value, field, here)
            if found:
                return found
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found = _find_nested(value, field, f"{path}[{index}]")
            if found:
                return found
    return None


def write_descriptive_table(descriptive: dict[str, Any], path: str) -> int:
    rows: list[dict[str, Any]] = []
    for column, stats in (descriptive.get("numeric") or {}).items():
        row = {"variable": column, "type": "numeric", "unit": stats.get("unit")}
        for key in ("n", "n_missing", "mean", "sd", "median", "q1", "q3", "iqr",
                    "min", "max", "cv", "skewness", "kurtosis_excess"):
            row[key] = stats.get(key)
        if isinstance(stats.get("shapiro"), dict):
            row["shapiro_W"] = stats["shapiro"].get("W")
            row["shapiro_p"] = stats["shapiro"].get("p")
        rows.append(row)
    for column, stats in (descriptive.get("categorical") or {}).items():
        row = {"variable": column, "type": "categorical", "unit": None,
               "n": stats.get("n"), "n_missing": stats.get("n_missing")}
        for level in stats.get("levels", []):
            row[f"level:{level['level']}"] = level.get("proportion")
        rows.append(row)
    frame = pd.DataFrame(rows)
    frame.to_csv(path, index=False)
    return len(rows)


def write_inference_table(inference: dict[str, Any], path: str) -> int:
    rows: list[dict[str, Any]] = []
    primary = inference.get("primary") or {}
    if primary:
        rows.append(_summary_row("primary", primary))
    for item in inference.get("others", []):
        rows.append(_summary_row(f"{item.get('outcome')} ~ {item.get('group')}", item.get("result") or {},
                                 outcome=item.get("outcome"), group=item.get("group")))
    for item in inference.get("correlations", []):
        result = item.get("result") or {}
        rows.append({
            "label": f"corr {item.get('x')} x {item.get('y')}",
            "test": "Pearson / Spearman",
            "p": result.get("pearson_p"),
            "p_adjusted": item.get("p_holm"),
            "effect": result.get("pearson_r"),
            "effect_name": "Pearson r",
            "ci_low": (result.get("pearson_ci95") or [None, None])[0],
            "ci_high": (result.get("pearson_ci95") or [None, None])[1],
            "n": result.get("n"),
        })
    for item in inference.get("categorical_associations", []):
        result = item.get("result") or {}
        rows.append({
            "label": f"assoc {item.get('a')} x {item.get('b')}",
            "test": result.get("test"),
            "p": result.get("p"),
            "effect": result.get("cramers_v"),
            "effect_name": "Cramer's V",
            "ci_low": (result.get("cramers_v_ci95") or [None, None])[0],
            "ci_high": (result.get("cramers_v_ci95") or [None, None])[1],
            "n": None,
        })
    frame = pd.DataFrame(rows)
    frame.to_csv(path, index=False)
    return len(rows)


def _summary_row(label: str, result: dict[str, Any], outcome: str | None = None,
                 group: str | None = None) -> dict[str, Any]:
    effect = result.get("effect_size") or {}
    row: dict[str, Any] = {"label": label, "outcome": outcome, "group": group,
                           "test": result.get("primary_test")}
    ttest = result.get("ttest_welch") or result.get("ttest_student") or {}
    row["statistic"] = ttest.get("t") or (result.get("anova") or {}).get("F") or \
        (result.get("kruskal_wallis") or {}).get("H") or (result.get("welch_anova") or {}).get("F")
    row["df"] = ttest.get("df")
    row["p"] = ttest.get("p") or (result.get("anova") or {}).get("p") or \
        (result.get("kruskal_wallis") or {}).get("p") or (result.get("welch_anova") or {}).get("p")
    row["effect_name"] = effect.get("name") or result.get("effect_size_name")
    row["effect"] = effect.get("value") if isinstance(effect, dict) else None
    ci = (effect.get("ci95") if isinstance(effect, dict) else None) or []
    row["ci_low"] = ci[0] if len(ci) == 2 else None
    row["ci_high"] = ci[1] if len(ci) == 2 else None
    return row


def render_report(result: dict[str, Any]) -> str:
    lines: list[str] = []
    data = result.get("data") or {}
    cleaning = result.get("cleaning") or {}
    descriptive = result.get("descriptive") or {}
    inference = result.get("inference") or {}
    primary = inference.get("primary") or {}
    lines.append(f"# 案例分析报告：{result.get('case_id')}")
    lines.append("")
    lines.append(f"状态：**{result.get('status')}** ｜ 生成时间（UTC）：{result.get('generated_at_utc')}")
    lines.append("")
    lines.append("## 1. 数据与口径")
    source = data.get("source") or {}
    lines.append(f"- 输入文件：`{source.get('path')}`（{source.get('loader')}，{source.get('rows')} 行 × {len(source.get('columns') or [])} 列）")
    lines.append(f"- 文件 sha256：`{source.get('sha256')}`")
    units = data.get("units") or {}
    known_units = {k: v for k, v in units.items() if v}
    if known_units:
        lines.append("- 识别到的单位：" + "，".join(f"{k} ({v})" for k, v in known_units.items()))
    else:
        lines.append("- 识别到的单位：无（未在字段名或数据字典中找到单位；已列入待确认）")
    lines.append("")
    lines.append("## 2. 清洗记录（全部可复算）")
    dup = cleaning.get("duplicates") or {}
    missing = cleaning.get("missing") or {}
    dropped = cleaning.get("dropped_rows") or {}
    lines.append(f"- 重复行：删除 {dup.get('exact_duplicates_removed')} 行（规则：{dup.get('rule')}）")
    lines.append(f"- 缺失值：{missing.get('rows_with_any_missing')} 行含缺失；按分析变量整行剔除 {dropped.get('rows_removed')} 行"
                 f"（规则：{dropped.get('rule')}，未做任何插补）")
    coercion = cleaning.get("coercion") or {}
    if coercion.get("coerced_numeric"):
        lines.append(f"- 类型转换：{', '.join(coercion['coerced_numeric'])} 由字符串转为数值"
                     f"（处理了单位/千分位/百分号；失败计数见 cleaning_log.json）")
    outliers = cleaning.get("outliers") or {}
    flagged = sum((v or {}).get("both_flags", 0) for v in (outliers.get("columns") or {}).values())
    lines.append(f"- 异常值：IQR+MAD 双规则标记 {flagged} 个值，**保留原值**参与主分析，另给剔除版敏感性结果")
    lines.append("")
    lines.append("## 3. 描述统计（节选）")
    lines.append("")
    lines.append("| 变量 | n | 均值 | SD | 中位数 | IQR | 单位 |")
    lines.append("|-|-|-|-|-|-|-|")
    for column, stats in list((descriptive.get("numeric") or {}).items())[:12]:
        lines.append(f"| {column} | {stats.get('n')} | {_fmt(stats.get('mean'))} | {_fmt(stats.get('sd'))} | "
                     f"{_fmt(stats.get('median'))} | {_fmt(stats.get('iqr'))} | {stats.get('unit') or '未标注'} |")
    lines.append("")
    lines.append("## 4. 假设检验与方法选择")
    if primary:
        lines.append(f"- 建议主检验：**{primary.get('primary_test')}**")
        normality = primary.get("normality") or {}
        lines.append(f"- 正态性（Shapiro-Wilk）：全部组在 α=0.05 下正态 = {normality.get('all_groups_normal_at_alpha')}")
        variance = primary.get("variance") or {}
        lines.append(f"- 方差齐性（Levene, center=median）：p = {_fmt(variance.get('p'))}，"
                     f"方差相等 = {variance.get('equal_variance_at_alpha')}")
        lines.append("- 方法选择理由：见 `references/test_selection.md` 决策树；参数与非参数结果同时给出，不因显著性反复换方法。")
    lines.append("")
    lines.append("## 5. 主要结果")
    if primary:
        ttest = primary.get("ttest_welch") or primary.get("ttest_student") or {}
        anova = primary.get("anova") or {}
        kruskal = primary.get("kruskal_wallis") or {}
        effect = primary.get("effect_size") or {}
        diff = primary.get("mean_difference") or {}
        lines.append(f"- 检验统计量：t/F/H = {_fmt(ttest.get('t') or anova.get('F') or kruskal.get('H'))}，"
                     f"p = {_fmt(ttest.get('p') or anova.get('p') or kruskal.get('p'))}")
        if effect.get("value") is not None:
            ci = effect.get("ci95") or [None, None]
            lines.append(f"- 效应量：{effect.get('name')} = {_fmt(effect.get('value'))}，"
                         f"95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]（{effect.get('direction')}）")
        if diff.get("estimate") is not None:
            ci = diff.get("ci95") or [None, None]
            lines.append(f"- 均值差：{_fmt(diff.get('estimate'))}，95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]（{diff.get('direction')}）")
        lines.append("- 解释规则：p 值只说明“在零假设下出现这么极端结果的概率”，不等于效应大小，也不等于实际意义。")
    lines.append("")
    lines.append("## 6. 不确定性与限制")
    for item in result.get("limitations") or []:
        lines.append(f"- {item}")
    for item in result.get("human_confirmation") or []:
        lines.append(f"- 待人工确认：{item}")
    lines.append("")
    lines.append("## 7. 复现方式")
    lines.append(f"- 随机种子：{(result.get('run_manifest') or {}).get('seed')}；舍入：6 位有效数字；输出稳定排序。")
    lines.append("- 复算：`python scripts/analyze.py --input <同一文件> --group <同一分组变量> --target <同一结局变量> "
                 "--out <新目录> --seed <同一随机种子>`，`result.json` 的数值应逐位一致。")
    lines.append("")
    lines.append("## 8. 变更记录")
    for item in result.get("change_log") or []:
        lines.append(f"- {item}")
    return "\n".join(lines) + "\n"


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{util.round_sig(value, 6)}"
    return str(value)


def write_all(out_dir: str, result: dict[str, Any], figures_index: dict[str, Any],
              run_log_text: str) -> dict[str, Any]:
    util.ensure_dir(out_dir)
    descriptive = result.get("descriptive") or {}
    inference = result.get("inference") or {}
    n_desc = write_descriptive_table(descriptive, os.path.join(out_dir, "descriptive.csv"))
    n_inf = write_inference_table(inference, os.path.join(out_dir, "inference.csv"))
    assumptions = result.get("assumptions") or {}
    util.write_json(os.path.join(out_dir, "assumptions.csv.json"), assumptions)
    util.write_json(os.path.join(out_dir, "cleaning_log.json"), result.get("cleaning") or {})
    util.write_json(os.path.join(out_dir, "run_meta.json"), result.get("run_manifest") or {})
    result["figures"] = figures_index
    util.write_json(os.path.join(out_dir, "result.json"), result)
    util.write_text(os.path.join(out_dir, "report.md"), render_report(result))
    util.write_text(os.path.join(out_dir, "logs", "run.log"), run_log_text)
    return {"descriptive_rows": n_desc, "inference_rows": n_inf,
            "files": ["result.json", "report.md", "descriptive.csv", "inference.csv",
                      "cleaning_log.json", "run_meta.json", "logs/run.log", "figures/index.json"]}
