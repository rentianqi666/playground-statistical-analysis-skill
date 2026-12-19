#!/usr/bin/env python3
"""Map the canonical v5 result to a case output_contract.

Rules:
* Required contract fields are written at the root under their original names.
* JSON-Schema `properties` are optional unless listed in `required`.
* Base/system fields (case_id, status, outputs, n_rows, ...) are protected; a
  contract collision is recorded rather than silently overwriting system truth.
* A required field that cannot be mapped is null plus a missing_reason.
* Agent contract_values are accepted only for declared, non-computed fields.
"""
from __future__ import annotations

import re
from typing import Any

from . import case_adapter as ca

COMPUTED_NAME_RE = re.compile(
    r"(^|_)(p|pvalue|p_value|p_raw|p_adj|p_adjusted|stat|statistic|test_stat|effect|effect_size|"
    r"ci|ci_low|ci_lower|ci_upper|ci_high|n|n_rows|sample_size|mean|sd|median|df|degrees_of_freedom|"
    r"alpha|f_stat|t_stat|u_stat|h_stat|chi2|chi_square|p_value_primary|effect_size_primary)(_|$)",
    re.I,
)
METADATA_FIELDS = {"case_id", "status", "analysis_status", "contract_status", "verification_status",
                   "outputs", "n_rows", "n_columns", "variables", "key_findings", "assumptions",
                   "uncertainties", "schema_declared", "table_selection", "failures", "seed",
                   "confidence_level", "raw_snapshot", "code_paths", "logs", "environment",
                   "dataset", "data_source", "data_dictionary", "units", "missing_codes", "warnings",
                   "evidence", "analysis_summary", "limitations", "version"}


def _norm(name: str) -> str:
    return ca.norm_key(name)


def _primary(base: dict[str, Any]) -> dict[str, Any]:
    return base.get("primary_result") or {}


def _primary_effect(base: dict[str, Any]) -> dict[str, Any]:
    return _primary(base).get("effect_size") or {}


def _ci_part(value: Any, kind: str) -> Any:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    return value[0] if kind == "low" else value[1]


def _direct_values(base: dict[str, Any]) -> dict[str, tuple[Any, str]]:
    p = _primary(base)
    eff = _primary_effect(base)
    return {
        "p_value": (p.get("p_raw"), "primary_result.p_raw"),
        "p": (p.get("p_raw"), "primary_result.p_raw"),
        "pvalue": (p.get("p_raw"), "primary_result.p_raw"),
        "p_raw": (p.get("p_raw"), "primary_result.p_raw"),
        "pvalue_raw": (p.get("p_raw"), "primary_result.p_raw"),
        "p_adjusted": (p.get("p_adjusted"), "primary_result.p_adjusted"),
        "p_adj": (p.get("p_adjusted"), "primary_result.p_adjusted"),
        "pvalue_adjusted": (p.get("p_adjusted"), "primary_result.p_adjusted"),
        "statistic": (p.get("statistic"), "primary_result.statistic"),
        "stat": (p.get("statistic"), "primary_result.statistic"),
        "test_statistic": (p.get("statistic"), "primary_result.statistic"),
        "statistic_name": (p.get("statistic_name"), "primary_result.statistic_name"),
        "test": (p.get("test"), "primary_result.test"),
        "method": (p.get("method"), "primary_result.method"),
        "method_used": (p.get("method"), "primary_result.method"),
        "test_name": (p.get("test"), "primary_result.test"),
        "df": (p.get("df"), "primary_result.df"),
        "degrees_of_freedom": (p.get("df"), "primary_result.df"),
        "effect_size": (eff.get("value"), "primary_result.effect_size.value"),
        "effect": (eff.get("value"), "primary_result.effect_size.value"),
        "effect_value": (eff.get("value"), "primary_result.effect_size.value"),
        "effect_name": (eff.get("name"), "primary_result.effect_size.name"),
        "effect_size_name": (eff.get("name"), "primary_result.effect_size.name"),
        "ci95": (eff.get("ci95"), "primary_result.effect_size.ci95"),
        "confidence_interval": (eff.get("ci95"), "primary_result.effect_size.ci95"),
        "ci_lower": (_ci_part(eff.get("ci95"), "low"), "primary_result.effect_size.ci95[0]"),
        "ci_upper": (_ci_part(eff.get("ci95"), "high"), "primary_result.effect_size.ci95[1]"),
        "ci_low": (_ci_part(eff.get("ci95"), "low"), "primary_result.effect_size.ci95[0]"),
        "ci_high": (_ci_part(eff.get("ci95"), "high"), "primary_result.effect_size.ci95[1]"),
        "n": (p.get("n") if p.get("n") is not None else p.get("n_pairs"), "primary_result.n"),
        "sample_size": (p.get("n") if p.get("n") is not None else p.get("n_pairs"), "primary_result.n"),
        "n_total": (p.get("n"), "primary_result.n"),
        "alpha": (p.get("alpha"), "primary_result.alpha"),
        "conclusion": (p.get("conclusion"), "primary_result.conclusion"),
        "interpretation": (p.get("conclusion"), "primary_result.conclusion"),
        "mean_difference": ((p.get("mean_difference") or {}).get("estimate")
                            if isinstance(p.get("mean_difference"), dict) else p.get("mean_difference"),
                            "primary_result.mean_difference.estimate"),
        "report_path": (base.get("report"), "system_root:report"),
        "report_file": (base.get("report"), "system_root:report"),
        "report_md": (base.get("report"), "system_root:report"),
        "cleaned_table_path": (base.get("cleaned_table"), "system_root:cleaned_table"),
        "cleaned_table_file": (base.get("cleaned_table"), "system_root:cleaned_table"),
        "cleaned_table_csv": (base.get("cleaned_table"), "system_root:cleaned_table"),
        "figure_paths": (base.get("figures"), "system_root:figures"),
        "figures_paths": (base.get("figures"), "system_root:figures"),
        "artifact_paths": (base.get("artifacts"), "system_root:artifacts"),
        "artifacts_list": (base.get("artifacts"), "system_root:artifacts"),
        "analysis_status_detail": ((base.get("status_detail") or {}).get("analysis"), "status_detail.analysis"),
        "contract_status_detail": ((base.get("status_detail") or {}).get("contract"), "status_detail.contract"),
        "verification_status_detail": ((base.get("status_detail") or {}).get("verification"), "status_detail.verification"),
    }


# alias -> canonical target names (canonical names are root keys or _direct_values()/
# _special_values() keys). Both English and Chinese spellings are supported.
FIELD_ALIASES: dict[str, list[str]] = {
    "p_value_primary": ["p_value"], "primary_p_value": ["p_value"], "p_primary": ["p_value"],
    "adjusted_p": ["p_adjusted"], "padj": ["p_adjusted"], "p_adj": ["p_adjusted"],
    "pvalue_adjusted": ["p_adjusted"], "q_value": ["p_adjusted"], "p_fdr": ["p_adjusted"],
    "test_stat": ["statistic"], "teststatistic": ["statistic"], "statistic_value": ["statistic"],
    "statval": ["statistic"], "stat": ["statistic"],
    "df1": ["df_first"], "numerator_df": ["df_first"], "df2": ["df_second"], "denominator_df": ["df_second"],
    "effect": ["effect_size"], "effectsize": ["effect_size"], "effect_estimate": ["effect_size"],
    "effect_value": ["effect_size"], "estimate": ["effect_size"],
    "effect_label": ["effect_name"], "effect_measure": ["effect_name"], "effect_type": ["effect_name"],
    "ci": ["confidence_interval"], "confidenceinterval": ["confidence_interval"], "ci95": ["confidence_interval"],
    "ci_95": ["confidence_interval"], "interval": ["confidence_interval"],
    "ci_lower": ["ci_low"], "lower_ci": ["ci_low"], "ci_low_95": ["ci_low"],
    "ci_upper": ["ci_high"], "upper_ci": ["ci_high"], "ci_high_95": ["ci_high"],
    "lower_bound": ["ci_low"], "upper_bound": ["ci_high"], "lower": ["ci_low"], "upper": ["ci_high"],
    "samplesize": ["n"], "sample_size": ["n"], "n_used": ["n"], "n_complete": ["n"],
    "n_analyzed": ["n"], "n_analysed": ["n"], "observations": ["n"],
    "nrows": ["n_rows"], "n_obs": ["n_rows"], "row_count": ["n_rows"], "rows": ["n_rows"],
    "mean_diff": ["mean_difference"], "mean_difference": ["mean_difference"], "difference": ["mean_difference"],
    "test_name": ["test"], "testname": ["test"], "analysis_test": ["test"], "statistical_test": ["test"],
    "method_used": ["method"], "analysis_method": ["method"], "model": ["method"],
    "interpretation": ["conclusion"], "takeaway": ["conclusion"],
    "abstract": ["summary"], "analysis_summary": ["summary"], "overview": ["summary"],
    "executive_summary": ["summary"], "executivesummary": ["summary"],
    "statistical_results": ["results"], "test_results": ["results"], "results_json": ["results"],
    "keyfindings": ["key_findings"], "main_findings": ["key_findings"], "key_results": ["key_findings"],
    "assumption_checks": ["assumptions"], "preconditions": ["assumptions"],
    "statistical_assumptions": ["assumptions"], "uncertainty": ["uncertainties"],
    "limits": ["limitations"], "caveats": ["limitations"], "remaining_uncertainties": ["limitations"],
    "dataquality": ["data_quality"], "quality": ["data_quality"], "data_quality_summary": ["data_quality"],
    "source": ["sources"], "provenance": ["sources"], "citations": ["sources"],
    "data_sources": ["sources"], "references": ["sources"],
    "output": ["outputs"], "artifacts": ["outputs"], "files": ["outputs"], "file_paths": ["outputs"],
    "deliverables": ["outputs"], "plots": ["figures"], "charts": ["figures"],
    "visualizations": ["figures"], "figure_paths": ["figures"],
    "cleanedtable": ["cleaned_table"], "cleaned_data": ["cleaned_table"], "clean_table": ["cleaned_table"],
    "clean_data": ["cleaned_table"], "analysis_table": ["cleaned_table"], "clean_csv": ["cleaned_table"],
    "rawsnapshot": ["raw_snapshot"], "raw_data": ["raw_snapshot"], "original_data": ["raw_snapshot"],
    "raw_file": ["raw_snapshot"], "raw_snapshot_path": ["raw_snapshot"],
    "reportpath": ["report"], "report_file": ["report"], "report_md": ["report"],
    "analysisplan": ["analysis_plan"], "plan": ["analysis_plan"], "plan_json": ["analysis_plan"],
    "verification_report": ["verification"], "validation": ["verification"], "checks": ["verification"],
    "validation_result": ["verification"],
    "datadictionary": ["data_dictionary"], "codebook": ["data_dictionary"],
    "variable_dictionary": ["data_dictionary"], "unit": ["units"], "measurement_units": ["units"],
    "columns": ["variables"], "fields": ["variables"], "column_names": ["variables"],
    "variable_names": ["variables"], "field_names": ["variables"],
    "significance_level": ["alpha"], "missing": ["missing_values"], "missing_data": ["missing_values"],
    "missing_summary": ["missing_values"], "missing_cells": ["missing_values"],
    "missing_count": ["missing_values"], "missing_codes": ["missing_values"],
    "outlier": ["outliers"], "outlier_scan": ["outliers"], "outlier_summary": ["outliers"],
    "outlier_analysis": ["outliers"], "duplicate_rows": ["duplicates"], "duplicate_summary": ["duplicates"],
    "random_seed": ["seed"], "rng_seed": ["seed"], "code_files": ["code_paths"],
    "scripts": ["code_paths"], "source_code": ["code_paths"], "log": ["logs"], "run_log": ["logs"],
    "versions": ["environment"], "runtime": ["environment"], "env": ["environment"],
    "contract_report": ["contract_report"], "contract_fields": ["contract_report"],
    "state": ["status"], "result_status": ["status"], "case": ["case_id"], "caseid": ["case_id"],
    "id": ["case_id"], "ncols": ["n_columns"], "columns_count": ["n_columns"], "column_count": ["n_columns"],
    "analysisstatus": ["analysis_status"], "contractstatus": ["contract_status"],
    "verificationstatus": ["verification_status"],
    "statusdetail": ["status_detail"],
    "version": ["version"], "warnings_list": ["warnings"], "proof": ["evidence"],
    "supporting_evidence": ["evidence"],
    # Chinese field names
    "p值": ["p_value"], "显著性p值": ["p_value"], "检验p值": ["p_value"],
    "校正p值": ["p_adjusted"], "调整p值": ["p_adjusted"], "校正后的p值": ["p_adjusted"],
    "p值校正": ["p_adjusted"], "统计量": ["statistic"], "检验统计量": ["statistic"], "统计值": ["statistic"],
    "自由度": ["df"], "效应量": ["effect_size"], "效应大小": ["effect_size"], "效应值": ["effect_size"],
    "效应量名称": ["effect_name"], "效应量指标": ["effect_name"], "效应类型": ["effect_name"],
    "置信区间": ["confidence_interval"], "置信范围": ["confidence_interval"],
    "置信区间下限": ["ci_low"], "置信下限": ["ci_low"], "置信区间上限": ["ci_high"], "置信上限": ["ci_high"],
    "样本量": ["n"], "样本数": ["n"], "例数": ["n"], "观测数": ["n"], "样本大小": ["n"],
    "行数": ["n_rows"], "记录数": ["n_rows"], "数据行数": ["n_rows"], "均值差": ["mean_difference"],
    "均数差": ["mean_difference"], "平均差": ["mean_difference"], "检验": ["test"],
    "检验方法": ["method"], "统计方法": ["method"], "方法": ["method"], "模型": ["method"],
    "结论": ["conclusion"], "解释": ["conclusion"], "解读": ["conclusion"], "结果解释": ["conclusion"],
    "摘要": ["summary"], "分析摘要": ["summary"], "概要": ["summary"], "总结": ["summary"],
    "执行摘要": ["summary"], "结果": ["results"], "分析结果": ["results"], "统计结果": ["results"],
    "主结果": ["primary_result"], "主要结果": ["primary_result"], "发现": ["key_findings"],
    "关键发现": ["key_findings"], "主要发现": ["key_findings"], "假设": ["assumptions"],
    "前提": ["assumptions"], "前提条件": ["assumptions"], "假设检查": ["assumptions"],
    "不确定性": ["uncertainties"], "剩余不确定性": ["uncertainties"], "局限": ["limitations"],
    "局限性": ["limitations"], "限制": ["limitations"], "数据质量": ["data_quality"], "质量": ["data_quality"],
    "来源": ["sources"], "数据来源": ["sources"], "来源定位": ["sources"], "证据": ["evidence"],
    "输出": ["outputs"], "产物": ["outputs"], "交付物": ["outputs"], "文件": ["outputs"], "文件路径": ["outputs"],
    "图": ["figures"], "图表": ["figures"], "图件": ["figures"], "可视化": ["figures"],
    "清洗表": ["cleaned_table"], "清洗后的数据": ["cleaned_table"], "清洗数据": ["cleaned_table"],
    "清洗后数据": ["cleaned_table"], "原始数据": ["raw_snapshot"], "原始快照": ["raw_snapshot"],
    "原始数据快照": ["raw_snapshot"], "报告": ["report"], "报告路径": ["report"], "报告文件": ["report"],
    "计划": ["analysis_plan"], "分析计划": ["analysis_plan"], "验证": ["verification"], "核验": ["verification"],
    "校验": ["verification"], "验证报告": ["verification"], "数据字典": ["data_dictionary"],
    "变量说明": ["data_dictionary"], "变量字典": ["data_dictionary"], "单位": ["units"],
    "变量": ["variables"], "字段": ["variables"], "列": ["variables"], "列名": ["variables"],
    "缺失值": ["missing_values"], "缺失": ["missing_values"], "缺失情况": ["missing_values"],
    "缺失统计": ["missing_values"], "异常值": ["outliers"], "离群值": ["outliers"], "异常": ["outliers"],
    "重复记录": ["duplicates"], "重复行": ["duplicates"], "重复": ["duplicates"],
    "随机种子": ["seed"], "种子": ["seed"], "代码": ["code_paths"], "脚本": ["code_paths"],
    "代码路径": ["code_paths"], "日志": ["logs"], "运行日志": ["logs"], "环境": ["environment"],
    "运行环境": ["environment"], "版本": ["version"], "合同": ["contract_report"], "合同报告": ["contract_report"],
    "状态": ["status"], "案例": ["case_id"], "案例编号": ["case_id"], "案例ID": ["case_id"],
    "案例标识": ["case_id"], "显著性水平": ["alpha"], "列数": ["n_columns"], "字段数": ["n_columns"],
    "列数量": ["n_columns"], "警告": ["warnings"], "提醒": ["warnings"],
    "分析状态": ["analysis_status"], "合同状态": ["contract_status"],
    "验证状态": ["verification_status"], "核验状态": ["verification_status"],
    "校验状态": ["verification_status"], "结果状态": ["status"], "整体状态": ["status"],
    "状态详情": ["status_detail"],
}

CONTAINS_ALIASES: list[tuple[str, str]] = sorted([
    ("effect_size_name", "effect_name"), ("confidence_interval", "confidence_interval"),
    ("significance_level", "alpha"), ("statistical_results", "results"), ("analysis_summary", "summary"),
    ("p_adjusted", "p_adjusted"), ("p_value", "p_value"), ("degrees_of_freedom", "df"),
    ("test_statistic", "statistic"), ("effect_size", "effect_size"), ("sample_size", "n"),
    ("case_id", "case_id"), ("n_rows", "n_rows"), ("data_quality", "data_quality"),
    ("data_dictionary", "data_dictionary"), ("cleaned_table", "cleaned_table"),
    ("raw_snapshot", "raw_snapshot"), ("analysis_plan", "analysis_plan"),
    ("key_findings", "key_findings"), ("primary_result", "primary_result"),
    ("missing_values", "missing_values"), ("effect_name", "effect_name"),
    ("ci_lower", "ci_low"), ("ci_upper", "ci_high"), ("ci_low", "ci_low"), ("ci_high", "ci_high"),
    ("ci95", "confidence_interval"), ("summary", "summary"), ("results", "results"),
    ("result", "results"), ("method", "method"), ("test", "test"), ("effect", "effect_size"),
    ("conclusion", "conclusion"), ("assumptions", "assumptions"), ("uncertainties", "uncertainties"),
    ("limitations", "limitations"), ("data_quality", "data_quality"), ("sources", "sources"),
    ("variables", "variables"), ("figures", "figures"), ("report", "report"), ("outputs", "outputs"),
    ("evidence", "evidence"), ("status", "status"), ("alpha", "alpha"), ("seed", "seed"),
    ("n_columns", "n_columns"), ("units", "units"), ("missing", "missing_values"),
    ("outliers", "outliers"), ("duplicates", "duplicates"), ("pvalue", "p_value"),
    ("p值", "p_value"), ("效应量名称", "effect_name"), ("效应量", "effect_size"),
    ("置信区间下限", "ci_low"), ("置信区间上限", "ci_high"), ("置信区间", "confidence_interval"),
    ("统计量", "statistic"), ("自由度", "df"), ("样本量", "n"), ("样本数", "n"),
    ("缺失值", "missing_values"), ("缺失", "missing_values"), ("异常值", "outliers"),
    ("离群值", "outliers"), ("重复记录", "duplicates"), ("重复", "duplicates"),
    ("数据质量", "data_quality"), ("数据来源", "sources"), ("来源", "sources"), ("证据", "evidence"),
    ("数据字典", "data_dictionary"), ("变量", "variables"), ("字段", "variables"),
    ("图表", "figures"), ("清洗表", "cleaned_table"), ("原始数据", "raw_snapshot"),
    ("结论", "conclusion"), ("摘要", "summary"), ("结果", "results"), ("假设", "assumptions"),
    ("不确定性", "uncertainties"), ("局限性", "limitations"), ("状态", "status"),
    ("案例", "case_id"), ("报告", "report"), ("计划", "analysis_plan"), ("验证", "verification"),
    ("代码", "code_paths"), ("日志", "logs"), ("环境", "environment"), ("单位", "units"),
    ("输出", "outputs"), ("产物", "outputs"), ("合同", "contract_report"),
], key=lambda x: -len(x[0]))


def _special_values(base: dict[str, Any]) -> dict[str, list[tuple[Any, str]]]:
    p = _primary(base)
    eff = _primary_effect(base)
    dq = base.get("data_quality") or {}
    df = p.get("df")
    df_first = df[0] if isinstance(df, (list, tuple)) and len(df) > 0 else df
    df_second = df[1] if isinstance(df, (list, tuple)) and len(df) > 1 else None
    mean_diff = p.get("mean_difference") if isinstance(p.get("mean_difference"), dict) else {}
    summary = base.get("analysis_summary") or (p.get("conclusion") if isinstance(p, dict) else None)
    return {
        "effect_size": [(eff.get("value"), "primary_result.effect_size.value"),
                        (eff.get("name"), "primary_result.effect_size.name"),
                        (eff, "primary_result.effect_size"),
                        (p, "primary_result")],
        "confidence_interval": [(eff.get("ci95"), "primary_result.effect_size.ci95"),
                                (mean_diff.get("ci95"), "primary_result.mean_difference.ci95"),
                                (p, "primary_result")],
        "method": [(p.get("method"), "primary_result.method"), (p.get("test"), "primary_result.test")],
        "test": [(p.get("test"), "primary_result.test"), (p.get("method"), "primary_result.method")],
        "summary": [(summary, "analysis_summary"), (base.get("key_findings"), "key_findings"),
                    (p, "primary_result")],
        "results": [(base.get("analysis_results"), "analysis_results"),
                    (base.get("primary_result"), "primary_result"),
                    (base.get("key_findings"), "key_findings")],
        "result": [(base.get("primary_result"), "primary_result"),
                   (base.get("analysis_results"), "analysis_results"),
                   (p.get("conclusion"), "primary_result.conclusion")],
        "primary_result": [(base.get("primary_result"), "primary_result")],
        "evidence": [(base.get("evidence"), "evidence"), (base.get("sources"), "sources")],
        "n": [(p.get("n") if p.get("n") is not None else p.get("n_pairs"), "primary_result.n"),
              (base.get("n_rows"), "system_root:n_rows")],
        "n_rows": [(base.get("n_rows"), "system_root:n_rows"),
                   (p.get("n") if p.get("n") is not None else p.get("n_pairs"), "primary_result.n")],
        "df": [(p.get("df"), "primary_result.df")],
        "df_first": [(df_first, "primary_result.df[0]")],
        "df_second": [(df_second, "primary_result.df[1]")],
        "alpha": [(p.get("alpha"), "primary_result.alpha"), (base.get("confidence_level"), "confidence_level")],
        "ci_level": [(base.get("confidence_level"), "confidence_level"),
                     (p.get("alpha"), "primary_result.alpha")],
        "missing_values": [(dq.get("missing_cells"), "data_quality.missing_cells"),
                           (dq, "data_quality"), (base.get("missing_codes"), "missing_codes")],
        "outliers": [(dq.get("outlier_scan"), "data_quality.outlier_scan"), (dq, "data_quality")],
        "duplicates": [(dq.get("n_exact_duplicate_rows"), "data_quality.n_exact_duplicate_rows"),
                       (dq, "data_quality")],
    }


def semantic_field(field: str, base: dict[str, Any], spec: dict[str, Any] | None = None) -> tuple[Any, str] | None:
    """Return (value, provenance) for a known semantic field, else None.

    Root names are authoritative. Otherwise candidates from English/Chinese
    aliases and the direct/special maps are selected by the contract type.
    """
    nk = _norm(field)
    root_map = {_norm(k): k for k in base}
    if nk in root_map:
        key = root_map[nk]
        return base[key], f"system_root:{key}"
    direct = _direct_values(base)
    special = _special_values(base)

    def canonical(name: str) -> list[tuple[Any, str]]:
        n = _norm(name)
        if n in root_map:
            return [(base[root_map[n]], f"system_root:{root_map[n]}")]
        if n in special:
            return special[n]
        if n in direct:
            return [direct[n]]
        return []

    candidates: list[tuple[Any, str]] = []
    if nk in special:
        candidates.extend(special[nk])
    elif nk in direct:
        candidates.append(direct[nk])
    for target in FIELD_ALIASES.get(nk, []):
        candidates.extend(canonical(target))
    if not candidates:
        for pattern, target in CONTAINS_ALIASES:
            if pattern in nk:
                candidates.extend(canonical(target))
                if candidates:
                    break
    if not candidates:
        return None
    if spec:
        for value, provenance in candidates:
            if value is not None and type_ok(value, spec):
                return value, provenance
    for value, provenance in candidates:
        if value is not None:
            return value, provenance
    return candidates[0]


def type_ok(value: Any, spec: dict[str, Any]) -> bool:
    typ = spec.get("type")
    allowed = typ if isinstance(typ, list) else ([typ] if isinstance(typ, str) else [])
    if allowed:
        ok = False
        for t in allowed:
            if t == "null" and value is None:
                ok = True
            elif t == "string" and isinstance(value, str):
                ok = True
            elif t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
                ok = True
            elif t == "integer" and isinstance(value, int) and not isinstance(value, bool):
                ok = True
            elif t == "boolean" and isinstance(value, bool):
                ok = True
            elif t == "array" and isinstance(value, list):
                ok = True
            elif t == "object" and isinstance(value, dict):
                ok = True
        if not ok:
            return False
    enum = spec.get("enum")
    if isinstance(enum, list) and value not in enum:
        return False
    return True


def agent_allowed(field: str, spec: dict[str, Any]) -> bool:
    nk = _norm(field)
    if nk in {_norm(x) for x in METADATA_FIELDS}:
        return False
    if COMPUTED_NAME_RE.search(nk):
        return False
    computed_cn = (
        "p值", "统计量", "统计值", "检验统计量", "自由度", "效应量", "效应大小", "效应值",
        "置信区间", "置信下限", "置信上限", "置信下界", "置信上界", "样本量", "样本数", "例数",
        "观测数", "行数", "记录数", "均值差", "均数差", "显著性水平", "分析结果", "统计结果",
        "主结果", "结果", "关键发现", "显著",
    )
    if any(token in nk for token in computed_cn):
        return False
    return True


def _status_string(state: str, allowed: list[str] | None) -> str:
    synonyms = {
        "ok": ["ok", "complete", "completed", "success", "successful", "passed", "pass"],
        "partial": ["partial", "incomplete", "blocked", "warning", "warnings"],
        "failed": ["failed", "error", "failure"],
    }
    if allowed:
        for candidate in synonyms.get(state, [state]):
            for value in allowed:
                if isinstance(value, str) and value.lower() == candidate:
                    return value
    # No enum-compatible synonym: keep the honest state string and let the type checker report it.
    return state


def overall_state(status_detail: dict[str, Any], verification_status: str | None = None) -> str:
    analysis = str(status_detail.get("analysis") or "partial")
    contract = str(status_detail.get("contract") or "unknown")
    verification = str(verification_status if verification_status is not None else status_detail.get("verification") or "pending")
    if analysis in ("failed", "no_data"):
        return "failed"
    if analysis == "partial" or contract in ("partial", "unverified"):
        return "partial"
    if verification in ("failed", "unverified", "pending"):
        return "partial"
    return "ok"


def choose_status(base: dict[str, Any], contract: dict[str, Any], verification_status: str | None = None) -> Any:
    sd = base.get("status_detail") or {}
    state = overall_state(sd, verification_status)
    spec: dict[str, Any] = {}
    for name, item in (contract.get("fields") or {}).items():
        if _norm(name) == "status":
            spec = item
            break
    typ = spec.get("type")
    if typ == "object" or (isinstance(typ, list) and "object" in typ and "string" not in typ):
        return {"analysis": sd.get("analysis"), "contract": sd.get("contract"),
                "verification": verification_status or sd.get("verification"), "overall": state}
    enum = spec.get("enum")
    return _status_string(state, enum if isinstance(enum, list) else None)


def fill_contract(base: dict[str, Any], contract: dict[str, Any], agent_values: dict[str, Any] | None = None,
                  verification_status: str | None = None) -> dict[str, Any]:
    fields = contract.get("fields") or {}
    required = list(contract.get("required_fields") or [])
    optional = list(dict.fromkeys([str(x) for x in (contract.get("optional_fields") or [])] +
                                   [f for f in fields if f not in required]))
    all_fields = list(dict.fromkeys(required + optional + [f for f in fields if f not in required]))
    agent_values = agent_values or {}
    result = dict(base)
    report: dict[str, Any] = {
        "contract_source": contract.get("source"),
        "raw_type": contract.get("raw_type"),
        "required_fields": required,
        "optional_fields": optional,
        "present_required": [], "missing_required": [],
        "present_optional": [], "optional_missing": [],
        "field_provenance": {}, "type_issues": [], "root_key_protections": [],
        "missing_required_nested": [], "type_issues_nested": [],
        "agent_values_used": [], "agent_values_rejected": [],
        "notes": list(contract.get("notes") or []) if isinstance(contract.get("notes"), list) else [],
    }
    base_keys = set(base)
    for field in all_fields:
        if _norm(field) == "status":
            continue
        spec = fields.get(field) or {}
        is_required = field in required
        resolved = semantic_field(field, base, spec)
        source = None
        value = None
        if resolved is not None:
            value, source = resolved
        if field in base_keys:
            value = base[field]
            source = f"system_root:{field}"
            if field in METADATA_FIELDS:
                report["root_key_protections"].append({"field": field, "system_value": value})
        if source is None and field in agent_values:
            if agent_allowed(field, spec):
                value = agent_values[field]
                source = "agent_contract_values"
                report["agent_values_used"].append(field)
            else:
                report["agent_values_rejected"].append({
                    "field": field, "reason": "computed/system field cannot be supplied by Agent"})
        elif source is not None and field in agent_values:
            report["agent_values_rejected"].append({
                "field": field, "reason": "system/computed mapping takes priority"})
        if source is None:
            if is_required:
                result[field] = None
                report["missing_required"].append(field)
                report["field_provenance"][field] = {"source": "missing",
                                                     "missing_reason": "no semantic mapping or Agent value"}
            else:
                report["optional_missing"].append(field)
            continue
        value = _adapt_nested_field(field, value, spec, base, report, field)
        result[field] = value
        report["field_provenance"][field] = {"source": source}
        if is_required:
            report["present_required"].append(field)
        else:
            report["present_optional"].append(field)
        if not type_ok(value, spec):
            report["type_issues"].append({"field": field, "value_type": type(value).__name__, "spec": spec})

    # status is handled after contract_status is known
    status_spec = fields.get("status") or {}
    required_status_issue = False
    if "status" in required and "status" not in result:
        result["status"] = None
        report["missing_required"].append("status")
        required_status_issue = True
    elif "status" not in result:
        result["status"] = None
    # status_detail uses the analysis status from base (runner sets it before fill)
    analysis_state = base.get("analysis_status") or (base.get("status_detail") or {}).get("analysis") or "partial"
    temp_detail = {"analysis": analysis_state, "contract": "unknown",
                   "verification": verification_status or base.get("verification_status") or "pending"}
    result["status_detail"] = temp_detail
    # preliminary contract_complete => needed for status choice; compute required issues except status type mismatch
    preliminary_required_issues = bool(report["missing_required"]) or bool(report["missing_required_nested"]) or bool(
        report["type_issues"]) or bool(report["type_issues_nested"])
    if not fields and not (contract.get("source") or required):
        contract_state = "unverified"
    elif preliminary_required_issues:
        contract_state = "partial"
    else:
        contract_state = "complete"
    temp_detail["contract"] = contract_state
    result["status_detail"] = temp_detail
    status_value = choose_status(result, contract, verification_status)
    result["status"] = status_value
    report["field_provenance"]["status"] = {"source": "system_status_mapping"}
    if "status" in required:
        if status_value is None:
            report["missing_required"].append("status")
        else:
            report["present_required"].append("status")
    elif "status" in optional and status_value is not None:
        report["present_optional"].append("status")
    if not type_ok(status_value, status_spec):
        report["type_issues"].append({"field": "status", "value_type": type(status_value).__name__,
                                      "spec": status_spec})
    # Recompute contract status now that status has been checked.
    required_issues = bool(report["missing_required"]) or bool(report["missing_required_nested"]) or bool(
        report["type_issues"]) or bool(report["type_issues_nested"])
    if not fields and not (contract.get("source") or required):
        contract_state = "unverified"
    elif required_issues:
        contract_state = "partial"
    else:
        contract_state = "complete"
    result["analysis_status"] = analysis_state
    result["contract_status"] = contract_state
    result["verification_status"] = verification_status or base.get("verification_status") or "pending"
    detail = {"analysis": analysis_state, "contract": contract_state,
              "verification": result["verification_status"]}
    result["status_detail"] = detail
    result["status"] = choose_status(result, contract, result["verification_status"])
    if not type_ok(result["status"], status_spec):
        # Avoid duplicating an already recorded issue.
        if not any(issue.get("field") == "status" for issue in report["type_issues"]):
            report["type_issues"].append({"field": "status", "value_type": type(result["status"]).__name__,
                                          "spec": status_spec})
        result["contract_status"] = "partial"
        detail["contract"] = "partial"
        result["status_detail"] = detail
    report["contract_status"] = result["contract_status"]
    report["status_detail"] = detail
    report["status_value"] = result["status"]
    report["note"] = ("Required fields are the only mandatory ones; JSON-Schema properties not listed in "
                      "required are optional. Every root field can be traced in field_provenance.")
    result["contract_report"] = report
    refresh_contract_aliases(result, contract)
    return result


_STATUS_ALIASES = {"status", "state", "resultstatus", "overallstatus", "状态", "结果状态", "整体状态"}
_ANALYSIS_STATUS_ALIASES = {"analysisstatus", "分析状态"}
_CONTRACT_STATUS_ALIASES = {"contractstatus", "合同状态"}
_VERIFICATION_STATUS_ALIASES = {"verificationstatus", "验证状态", "核验状态", "校验状态"}
_VERIFICATION_OBJECT_ALIASES = {"verification", "验证", "核验", "校验", "验证报告", "核验报告", "validation"}
_CONTRACT_OBJECT_ALIASES = {"contract", "contract_report", "合同", "合同报告"}
_STATUS_DETAIL_ALIASES = {"statusdetail", "状态详情"}


def refresh_contract_aliases(result: dict[str, Any], contract: dict[str, Any]) -> dict[str, Any]:
    """Keep lifecycle aliases (e.g. Chinese 状态/验证) in sync with root truth."""
    fields = contract.get("fields") or {}
    for field in list(fields):
        nk = _norm(field)
        if nk in _STATUS_ALIASES:
            result[field] = result.get("status")
        elif nk in _ANALYSIS_STATUS_ALIASES:
            result[field] = result.get("analysis_status")
        elif nk in _CONTRACT_STATUS_ALIASES:
            result[field] = result.get("contract_status")
        elif nk in _VERIFICATION_STATUS_ALIASES:
            result[field] = result.get("verification_status")
        elif nk in _VERIFICATION_OBJECT_ALIASES:
            result[field] = result.get("verification")
        elif nk in _CONTRACT_OBJECT_ALIASES:
            result[field] = result.get("contract_report")
        elif nk in _STATUS_DETAIL_ALIASES:
            result[field] = result.get("status_detail")
    return result


def _looks_like_result(obj: Any) -> bool:
    return isinstance(obj, dict) and any(k in obj for k in (
        "p_raw", "p_adjusted", "statistic", "effect_size", "method", "test", "n_pairs", "mean_difference"))


def _matching_key(obj: dict[str, Any], name: str) -> str | None:
    if name in obj:
        return name
    nk = _norm(name)
    for key in obj:
        if _norm(key) == nk:
            return key
    return None


def _accepts_null(spec: dict[str, Any]) -> bool:
    typ = spec.get("type")
    return typ == "null" or (isinstance(typ, list) and "null" in typ)


def _adapt_nested_field(field_name: str, value: Any, spec: dict[str, Any], base: dict[str, Any],
                        report: dict[str, Any], path: str, depth: int = 0) -> Any:
    """Adapt objects/arrays to nested JSON-schema property names.

    Existing keys are preserved; missing required properties are attempted
    through semantic aliases; unresolved required paths are recorded.
    The verifier recomputes nested required/type checks independently.
    """
    if value is None or depth > 7:
        return value
    typ = spec.get("type")
    allows_object = typ == "object" or (isinstance(typ, list) and "object" in typ) or (
        typ is None and isinstance(spec.get("properties"), dict))
    if allows_object and isinstance(value, dict) and isinstance(spec.get("properties"), dict):
        context = dict(base)
        context.update(value)
        if field_name == "primary_result" or _looks_like_result(value):
            context["primary_result"] = value
        required_subs = [str(x) for x in (spec.get("required") or [])]
        props = {str(k): v for k, v in (spec.get("properties") or {}).items()}
        names = list(dict.fromkeys(list(props) + required_subs))
        new_value = dict(value)
        for subname in names:
            subspec = props.get(subname) or {}
            found = False
            subvalue = None
            key = _matching_key(value, subname)
            if key is not None:
                candidate = value[key]
                if not subspec.get("type") or type_ok(candidate, subspec):
                    found = True
                    subvalue = candidate
            if not found:
                resolved = semantic_field(subname, context, subspec)
                if resolved is not None and resolved[0] is not None:
                    found = True
                    subvalue = resolved[0]
            if not found and key is not None:
                found = True
                subvalue = value[key]
            if found:
                adapted = _adapt_nested_field(subname, subvalue, subspec, context, report,
                                              f"{path}.{subname}", depth + 1)
                new_value[subname] = adapted
                if not type_ok(adapted, subspec):
                    report["type_issues_nested"].append({
                        "field": f"{path}.{subname}", "value_type": type(adapted).__name__, "spec": subspec})
            elif subname in required_subs:
                new_value[subname] = None
                if not _accepts_null(subspec):
                    report["missing_required_nested"].append(f"{path}.{subname}")
        return new_value
    allows_array = typ == "array" or (isinstance(typ, list) and "array" in typ) or (
        typ is None and isinstance(spec.get("items"), dict))
    if allows_array and isinstance(value, list) and isinstance(spec.get("items"), dict):
        item_spec = spec["items"]
        items = []
        for index, item in enumerate(value):
            context = dict(base)
            if isinstance(item, dict):
                context.update(item)
                if _looks_like_result(item):
                    context["primary_result"] = item
            adapted = _adapt_nested_field(f"{field_name}[{index}]", item, item_spec, context, report,
                                          f"{path}[{index}]", depth + 1)
            items.append(adapted)
            if not type_ok(adapted, item_spec):
                report["type_issues_nested"].append({
                    "field": f"{path}[{index}]", "value_type": type(adapted).__name__, "spec": item_spec})
        return items
    return value
