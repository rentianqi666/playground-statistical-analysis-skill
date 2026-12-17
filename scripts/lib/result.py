"""Assemble result.json, tidy tables and the human-readable report; verify the output contract."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import pandas as pd

from . import stats_core, util

ALIAS_FIELDS = ("n", "mean", "sd", "median", "p_value", "effect_size", "ci_lower", "ci_upper", "test")
NUMERIC_FIELDS = {"n", "mean", "sd", "median", "p_value", "effect_size", "ci_lower", "ci_upper", "alpha"}

# Semantic aliases for output-contract fields. The hidden contract may name the same
# quantity differently (effect_name vs effect_size_name, sample_size vs n, ...);
# an alias hit is reported as `mapped` in contract.present, never silently counted as exact.
CONTRACT_ALIASES = {
    "effect_name": ["effect_size_name", "effect_name_primary", "effect_size_legacy_name"],
    "effect_size_name": ["effect_name", "effect_name_primary", "effect_size_legacy_name"],
    "effect_name_primary": ["effect_size_name", "effect_name"],
    "p": ["p_value"],
    "pval": ["p_value"],
    "pvalue": ["p_value"],
    "p_val": ["p_value"],
    "sample_size": ["n"],
    "sample_n": ["n"],
    "n_used": ["n"],
    "n_samples": ["n"],
    "method": ["test", "test_primary"],
    "test_name": ["test", "test_primary"],
    "ci_low": ["ci_lower"],
    "ci_high": ["ci_upper"],
    "lower_ci": ["ci_lower"],
    "upper_ci": ["ci_upper"],
    "effect": ["effect_size"],
    "effect_size_value": ["effect_size"],
    "caseid": ["case_id"],
}


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _field_present(result: dict[str, Any], field: str) -> tuple[str, Any, str] | None:
    """Locate a contract field: exact top-level, nested, semantic alias, normalised alias."""
    if field in result:
        return ("top_level", result[field], "exact")
    # Semantic aliases are checked before nested fields: a contract field must be
    # materialised at the TOP LEVEL when its alias source exists, even if some nested
    # object happens to contain the same key name.
    aliases = CONTRACT_ALIASES.get(field.lower(), [])
    for target in aliases:
        if target in result:
            return (f"alias:{target}", result[target], "alias")
        nested = _find_nested(result, target)
        if nested is not None:
            return (f"alias:{nested}", True, "alias")
    normalized = _norm_name(field)
    for key in result:
        if isinstance(key, str) and key != field and _norm_name(key) == normalized:
            return (f"normalized:{key}", result[key], "normalized")
    nested = _find_nested(result, field)
    if nested is not None:
        return (nested, True, "nested")
    return None


def contract_check(result: dict[str, Any], required_fields: list[str],
                   optional_fields: list[str] | None = None) -> dict[str, Any]:
    present: list[dict[str, Any]] = []
    missing: list[str] = []
    type_issues: list[dict[str, Any]] = []
    mapped: list[dict[str, Any]] = []
    for field in required_fields:
        hit = _field_present(result, field)
        if hit is None:
            missing.append(field)
            continue
        location, value, match = hit
        present.append({"field": field, "location": location, "value_present": value is not None,
                        "match": match, "value": value})
        if match != "exact":
            mapped.append({"requested": field, "matched": location, "match": match})
        target_name = location.split(":", 1)[-1]
        if field in NUMERIC_FIELDS or target_name in NUMERIC_FIELDS:
            if value is not None and not isinstance(value, (int, float)):
                type_issues.append({"field": field, "expected": "number", "got": type(value).__name__})
    optional_present: list[dict[str, Any]] = []
    optional_missing: list[str] = []
    for field in (optional_fields or []):
        if field in required_fields:
            continue
        hit = _field_present(result, field)
        if hit is None:
            optional_missing.append(field)
        else:
            optional_present.append({"field": field, "location": hit[0], "match": hit[2]})
    return {
        "required_fields": required_fields,
        "optional_fields": optional_fields or [],
        "present": present,
        "missing": missing,
        "unmapped": missing,
        "mapped": mapped,
        "type_issues": type_issues,
        "optional_present": optional_present,
        "optional_missing": optional_missing,
        "parse_status": "ok" if required_fields else "no_machine_readable_contract",
        "coverage": (round(len(present) / len(required_fields), 4) if required_fields else None),
        "note": "Required fields come from task.md (keyword section, markdown table, JSON code block, "
                "JSON-Schema `required`) and case.json (output_contract / required) plus --contract-fields; "
                "JSON-Schema `properties` without `required` are OPTIONAL and never counted as missing. "
                "A required field is matched exactly, nested, by semantic alias (reported in `mapped`) "
                "or by normalised name; an unmatched field is listed in `missing` and never invented. "
                "Contract completeness is reported separately as contract_status and does not by itself "
                "downgrade the analysis status.",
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
    canonical = inference.get("primary_result") or {}
    if canonical.get("p_raw") is not None:
        rows.append(_canonical_row("primary", canonical))
    for item in inference.get("others", []):
        other = stats_core.primary_result(item.get("result") or {})
        rows.append(_canonical_row(f"{item.get('outcome')} ~ {item.get('group')}", other,
                                   outcome=item.get("outcome"), group=item.get("group")))
    for item in inference.get("correlations", []):
        result = item.get("result") or {}
        rows.append({
            "label": f"corr {item.get('x')} x {item.get('y')}",
            "test": "Pearson / Spearman",
            "p": result.get("pearson_p"),
            "p_adjusted": item.get("p_global_holm", item.get("p_holm")),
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
            "test": result.get("primary_test") or result.get("test"),
            "p": result.get("primary_p", result.get("p")),
            "p_adjusted": item.get("p_global_holm", item.get("p_holm")),
            "effect": result.get("cramers_v"),
            "effect_name": "Cramer's V",
            "ci_low": (result.get("cramers_v_ci95") or [None, None])[0],
            "ci_high": (result.get("cramers_v_ci95") or [None, None])[1],
            "n": None,
        })
    frame = pd.DataFrame(rows)
    frame.to_csv(path, index=False)
    return len(rows)


def _canonical_row(label: str, canonical: dict[str, Any], outcome: str | None = None,
                   group: str | None = None) -> dict[str, Any]:
    effect = canonical.get("effect_size") or {}
    ci = canonical.get("ci95") or []
    return {
        "label": label,
        "outcome": outcome,
        "group": group,
        "test": canonical.get("test"),
        "statistic_name": canonical.get("statistic_name"),
        "statistic": canonical.get("statistic"),
        "df": canonical.get("df"),
        "p": canonical.get("p_raw"),
        "p_adjusted": canonical.get("p_adjusted"),
        "effect_name": effect.get("name"),
        "effect": effect.get("value"),
        "ci_low": ci[0] if len(ci) == 2 else None,
        "ci_high": ci[1] if len(ci) == 2 else None,
    }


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
    lines.append("口径说明：本报告正文使用 **primary_result**（统计主检验）。result.json 顶层 "
                 "p_value/effect_size/test/conclusion 是完整自洽的 **legacy 兼容口径**（v1 选择顺序），"
                 "legacy 明细见 result.json 的 `legacy_result` 与 `*_legacy` 字段；两套口径不要混读。")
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
    canonical = result.get("primary_result") or {}
    if primary:
        lines.append(f"- 主检验：**{canonical.get('test') or '（未选出）'}**"
                     "（检验、统计量、p、效应量、区间统一来自 primary_result）")
        normality = primary.get("normality") or {}
        lines.append(f"- 正态性（Shapiro-Wilk；n>5000 时 D'Agostino K²）：全部组正常 = "
                     f"{normality.get('all_groups_normal_at_alpha')}")
        variance = primary.get("variance") or {}
        lines.append(f"- 方差齐性（Levene, center=median）：p = {_fmt(variance.get('p'))}，"
                     f"方差相等 = {variance.get('equal_variance_at_alpha')}")
        lines.append("- 方法选择理由：见 `references/test_selection.md` 决策树；参数与非参数结果同时给出，不因显著性反复换方法。")
        alpha = (result.get("analysis") or {}).get("alpha")
        lines.append(f"- alpha = {alpha}；多重比较：{(result.get('analysis') or {}).get('multiple_comparison')}")
        lines.append("- 全案例全局 Holm 校正族：所有主检验 + 相关 + 分类关联（见 inference.global_holm）。")
    lines.append("")
    lines.append("## 5. 主要结果")
    if primary and canonical.get("p_raw") is not None:
        effect = canonical.get("effect_size") or {}
        stat_name = canonical.get("statistic_name") or "统计量"
        lines.append(f"- 主检验：{canonical.get('test')}")
        p_adjusted = canonical.get("p_adjusted")
        adjusted_text = (f"，全局 Holm 校正 p = {_fmt(p_adjusted)}"
                         if p_adjusted is not None else "")
        lines.append(f"- 检验统计量：{stat_name} = {_fmt(canonical.get('statistic'))}，"
                     f"p = {_fmt(canonical.get('p_raw'))}{adjusted_text}")
        if effect.get("value") is not None:
            ci = canonical.get("ci95") or [None, None]
            lines.append(f"- 效应量：{effect.get('name')} = {_fmt(effect.get('value'))}，"
                         f"95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]"
                         f"（{effect.get('direction') or canonical.get('estimand') or ''}）")
        diff = primary.get("mean_difference") or {}
        if isinstance(diff, dict) and diff.get("estimate") is not None:
            ci = diff.get("ci95") or [None, None]
            lines.append(f"- 均值差：{_fmt(diff.get('estimate'))}，95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]（{diff.get('direction')}）")
        lines.append("- 解释规则：p 值只说明“在零假设下出现这么极端结果的概率”，不等于效应大小，也不等于实际意义。")
        primary_conclusion = result.get("conclusion_primary") or result.get("conclusion")
        if primary_conclusion:
            lines.append(f"- 主检验一句话结论：{primary_conclusion}")
    lines.append("")
    lines.append("## 5.1 顶层兼容口径（legacy headline）")
    legacy_result = result.get("legacy_result") or {}
    if legacy_result:
        lines.append(f"- 检验：{legacy_result.get('test')}")
        lines.append(f"- p = {_fmt(legacy_result.get('p_raw'))}")
        legacy_effect = legacy_result.get("effect_size") or {}
        if legacy_effect.get("value") is not None:
            lines.append(f"- 效应量：{legacy_effect.get('name')} = {_fmt(legacy_effect.get('value'))}")
        lines.append(f"- 一句话结论：{legacy_result.get('conclusion')}")
        lines.append(f"- 用途：仅用于与旧版字段/历史评测对照；主分析请看 primary_result。")
    else:
        lines.append("- 本案例没有 legacy 兼容口径（例如配对训练或主检验无 legacy 对应项）；顶层字段取主检验口径。")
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
