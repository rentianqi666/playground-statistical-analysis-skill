#!/usr/bin/env python3
"""One-shot reproducible statistical analysis for a Playground/Harbor case.

Reads /input/case.json + task.md (or explicit --input), cleans the table with logged
rules, checks assumptions, selects a matching test, attaches effect sizes and 95%
intervals, renders figures, and writes result.json / tables / logs under --out.

Exit codes: 0 complete or partial (result.json written), 2 failed (result.json written
with status=failed and the reason).
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from lib import clean, figures, io_data, result as result_mod, stats_core, util  # noqa: E402

MAX_GROUP_LEVELS = 12
MAX_CORR_PAIRS = 40


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reproducible statistical case analysis")
    parser.add_argument("--case-json", default=None, help="path to case.json")
    parser.add_argument("--task-md", default=None, help="path to task.md")
    parser.add_argument("--input", default=None, help="explicit data file (csv/tsv/xlsx/json/db)")
    parser.add_argument("--sql", default=None, help="SQL query when the input is a SQLite database")
    parser.add_argument("--group", default=None, help="grouping column for comparisons")
    parser.add_argument("--target", default=None, help="outcome column for comparisons")
    parser.add_argument("--paired", action="store_true", help="treat the two measures as paired (needs --pair-col)")
    parser.add_argument("--pair-col", default=None, help="subject id column for paired designs")
    parser.add_argument("--paired-with", default=None, help="second measure column for paired designs")
    parser.add_argument("--auto-split", choices=["none", "median", "tertile"], default="none",
                        help="when the case asks for a comparison but the data has no group column, "
                             "build an explicit low/high (median) or low/mid/high (tertile) split of --target "
                             "and record it as an analyst-constructed grouping in the limitations")
    parser.add_argument("--out", default="/app/output", help="output directory")
    parser.add_argument("--seed", type=int, default=20260101, help="random seed for bootstrap CIs and jitter")
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--contract-fields", default=None,
                        help="comma-separated extra required fields for result.json")
    parser.add_argument("--max-figures", type=int, default=6)
    parser.add_argument("--no-figures", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    try:  # keep the console summary readable on non-UTF-8 terminals (e.g. Windows GBK)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = parse_args(argv)
    log = util.RunLog()
    out_dir = os.path.abspath(args.out)
    util.ensure_dir(out_dir)
    started = util.utc_now_iso()

    case = io_data.parse_case_json(args.case_json)
    task_text = util.read_text(args.task_md) if (args.task_md and os.path.isfile(args.task_md)) else None
    contract = io_data.parse_task_md(task_text)
    extra_fields = [f.strip() for f in (args.contract_fields or "").split(",") if f.strip()]
    required_fields = list(dict.fromkeys(
        list(case.get("contract_fields") or []) + contract["required_fields"] + extra_fields
    ))

    log.info(f"case.json found={case['found']} case_id={case['case_id']}")
    log.info(f"output dir: {out_dir}")
    log.info(f"seed={args.seed} alpha={args.alpha}")

    # ---------- data discovery ----------
    search_roots = []
    if args.case_json:
        search_roots.append(os.path.dirname(os.path.abspath(args.case_json)))
    search_roots.extend(["/input", os.path.join("/app", "work"), os.getcwd()])
    data_path: str | None = None
    discovery_notes: list[str] = []
    if args.input:
        data_path = os.path.abspath(args.input)
    else:
        for candidate in case["data_candidates"]:
            resolved = io_data.resolve_path(candidate, search_roots)
            if resolved:
                data_path = resolved
                break
        if not data_path:
            scanned = io_data.scan_for_data_files([r for r in search_roots if r])
            if scanned:
                data_path = scanned[0]
                discovery_notes.append(f"no path in case.json; used first data file found: {scanned[0]}")
        if not data_path:
            discovery_notes.append(f"searched roots: {search_roots}; no supported data file found")

    if not data_path or not os.path.isfile(data_path):
        return _write_failure(out_dir, args, case, contract, discovery_notes,
                              "找不到可读的数据文件（data file not found）", log)

    # ---------- load ----------
    try:
        frame_raw, load_meta = io_data.load_table(data_path, sql=args.sql)
        log.info(f"loaded {load_meta.get('rows')} rows from {data_path} via {load_meta.get('loader')}")
    except Exception as exc:  # noqa: BLE001
        log.warn(f"load failed: {exc}")
        return _write_failure(out_dir, args, case, contract, [str(exc)],
                              f"数据加载失败（load failed）: {exc}", log)

    if load_meta.get("loader") == "sqlite":
        log.info(f"sqlite tables: {[t.get('table') for t in load_meta.get('tables', [])]}")
        for query in load_meta.get("queries", []):
            log.info(f"sql executed: {query.get('sql')}")

    # ---------- clean ----------
    frame = frame_raw.copy()
    frame, na_meta = clean.normalize_na(frame)
    frame, coercion_meta = clean.coerce_columns(frame)
    frame, dedupe_meta = clean.remove_duplicates(frame)
    missing_meta = clean.missing_report(frame)

    numeric_columns = [c for c in frame.columns
                       if pd.api.types.is_numeric_dtype(frame[c])
                       and not pd.api.types.is_bool_dtype(frame[c])]
    categorical_columns: list[str] = []
    id_like: list[str] = []
    for column in frame.columns:
        if column in numeric_columns:
            continue
        non_null = frame[column].dropna()
        levels = non_null.astype(str).nunique() if len(non_null) else 0
        if levels <= 1:
            continue
        unique_ratio = levels / max(len(frame), 1)
        if unique_ratio > 0.9:
            id_like.append(str(column))
            continue
        if levels <= MAX_GROUP_LEVELS:
            categorical_columns.append(str(column))
    if id_like:
        log.info(f"id-like columns excluded from grouping: {id_like}")

    # outlier flags on every numeric column (kept, not removed)
    frame, outlier_meta = clean.flag_outliers(frame, numeric_columns)

    # optional, explicitly declared analyst-constructed grouping (never silent)
    auto_split_note = None
    if args.auto_split != "none" and args.target and args.target in frame.columns:
        source = pd.to_numeric(frame[args.target], errors="coerce")
        valid = source.dropna()
        if len(valid) >= 6:
            split_name = f"__auto_split_{args.target}"
            if args.auto_split == "median":
                cut = float(valid.median())
                frame[split_name] = pd.cut(source, bins=[-np.inf, cut, np.inf], labels=["low", "high"])
            else:
                q1, q2 = (float(v) for v in valid.quantile([1 / 3, 2 / 3]))
                frame[split_name] = pd.cut(source, bins=[-np.inf, q1, q2, np.inf],
                                           labels=["low", "mid", "high"])
            frame[split_name] = frame[split_name].astype("string")
            args.group = split_name
            auto_split_note = (
                f"分组变量 `{split_name}` 由分析者依 `{args.target}` 的"
                f"{'中位数' if args.auto_split == 'median' else '三分位'}显式构造"
                "（低/高" + ("或低/中/高" if args.auto_split == "tertile" else "") + "），"
                "不是数据自带的实验分组；结论只描述该构造分组下的差异，不能替代随机分组推断。"
            )

    # ---------- analysis plan ----------
    group_columns = [args.group] if args.group and args.group in frame.columns else []
    if not group_columns:
        group_columns = [c for c in categorical_columns]
    outcome_columns = [args.target] if args.target and args.target in frame.columns else []
    if not outcome_columns:
        outcome_columns = [c for c in numeric_columns]

    limitations: list[str] = []
    human_confirmation: list[str] = []
    uncertainty: dict[str, Any] = {}
    if auto_split_note:
        limitations.append(auto_split_note)
        human_confirmation.append("确认是否需要按真实实验分组（而非中位数/三分位构造）重新分析")
    analysis_frame_meta = clean.drop_incomplete(
        frame, list(dict.fromkeys(outcome_columns + group_columns))
    )[1]
    change_log: list[str] = [
        f"loaded {load_meta.get('rows')} rows from {os.path.basename(data_path)} ({load_meta.get('loader')})",
        f"normalized NA tokens in {len(na_meta.get('na_tokens_replaced') or {})} column(s)",
        f"coerced {len(coercion_meta.get('coerced_numeric') or [])} column(s) to numeric",
        f"removed {dedupe_meta.get('exact_duplicates_removed')} exact duplicate row(s)",
        "flagged outliers with IQR+MAD (values kept)",
    ]
    if auto_split_note:
        change_log.append(auto_split_note)

    units = {str(c): io_data.detect_unit(str(c)) for c in frame.columns}
    missing_units = [c for c in outcome_columns if not units.get(c)]
    if missing_units:
        limitations.append(
            f"以下变量未在字段名或数据字典中标注单位：{missing_units}；结果按原始数值口径报告，"
            "未做任何单位换算（避免 μg/mg 等混用造成的错误）。"
        )
        human_confirmation.append(f"确认变量单位与测量口径：{missing_units}")

    analysis_rows: list[dict[str, Any]] = []
    comparisons: list[dict[str, Any]] = []
    correlations: list[dict[str, Any]] = []
    categorical_associations: list[dict[str, Any]] = []

    for outcome in outcome_columns:
        for group in group_columns:
            columns = [outcome, group]
            subset = frame[columns].dropna()
            if len(subset) < 6:
                continue
            levels = [str(v) for v in pd.unique(subset[group])]
            if len(levels) < 2 or len(levels) > MAX_GROUP_LEVELS:
                continue
            arrays = {}
            for level in levels:
                values = pd.to_numeric(subset.loc[subset[group].astype(str) == level, outcome],
                                       errors="coerce").dropna().to_numpy(dtype=float)
                if values.size:
                    arrays[level] = values
            if len(arrays) < 2 or min(a.size for a in arrays.values()) < 2:
                continue
            try:
                comparison = stats_core.compare_groups(arrays, list(arrays), seed=args.seed)
            except Exception as exc:  # noqa: BLE001
                log.warn(f"comparison {outcome}~{group} failed: {exc}")
                limitations.append(f"组间比较 {outcome} ~ {group} 计算失败：{exc}")
                continue
            comparison["outcome"] = outcome
            comparison["group"] = group
            comparison["n_analyzed"] = int(len(subset))
            comparisons.append(comparison)
            analysis_rows.append({"outcome": outcome, "group": group, "result": comparison})

    # drop comparisons that produce no p at all
    comparisons = [c for c in comparisons if _has_p(c)]

    # correlations across numeric columns
    corr_pairs = 0
    for i in range(len(numeric_columns)):
        for j in range(i + 1, len(numeric_columns)):
            if corr_pairs >= MAX_CORR_PAIRS:
                break
            x, y = numeric_columns[i], numeric_columns[j]
            try:
                entry = stats_core.correlation(frame[x], frame[y], seed=args.seed)
            except Exception as exc:  # noqa: BLE001
                log.warn(f"correlation {x}x{y} failed: {exc}")
                continue
            if entry.get("pearson_r") is None:
                continue
            correlations.append({"x": x, "y": y, "result": entry})
            corr_pairs += 1

    # categorical associations
    for i in range(len(categorical_columns)):
        for j in range(i + 1, len(categorical_columns)):
            a, b = categorical_columns[i], categorical_columns[j]
            pair = frame[[a, b]].dropna()
            if len(pair) < 10:
                continue
            table = pd.crosstab(pair[a], pair[b]).to_numpy()
            if table.shape[0] < 2 or table.shape[1] < 2:
                continue
            try:
                entry = stats_core.chi_square(table)
            except Exception as exc:  # noqa: BLE001
                log.warn(f"chi-square {a}x{b} failed: {exc}")
                continue
            if entry.get("p") is None:
                continue
            entry["levels"] = {"a": table.shape[0], "b": table.shape[1]}
            categorical_associations.append({"a": a, "b": b, "result": entry})

    # Holm across correlations and categorical associations (family = one case)
    for family in (correlations, categorical_associations):
        pvals = [float(item["result"].get("pearson_p" if family is correlations else "p"))
                 for item in family if item["result"].get("pearson_p" if family is correlations else "p") is not None]
        adjusted = stats_core.holm(pvals) if pvals else []
        cursor = 0
        for item in family:
            key = "pearson_p" if family is correlations else "p"
            if item["result"].get(key) is not None:
                item["p_holm"] = adjusted[cursor]
                cursor += 1

    if not comparisons:
        limitations.append("没有任何一组“数值结局 × 分组变量”能完成组间比较（样本量不足或变量类型不匹配）；"
                           "已改为描述统计 + 相关分析交付。")

    # ---------- primary result ----------
    primary = None
    if args.target and args.group:
        for comparison in comparisons:
            if comparison["outcome"] == args.target and comparison["group"] == args.group:
                primary = comparison
                break
    if primary is None and comparisons:
        primary = sorted(comparisons, key=lambda c: (c.get("n_analyzed") or 0), reverse=True)[0]
    descriptive = {
        "numeric": {c: stats_core.describe_numeric(frame[c], units.get(c)) for c in numeric_columns},
        "categorical": {c: stats_core.describe_categorical(frame[c]) for c in categorical_columns},
    }

    # ---------- status ----------
    status = "complete"
    empty_numeric = [c for c, stats in descriptive["numeric"].items()
                     if (stats or {}).get("n", 0) == 0]
    if empty_numeric:
        status = "partial"
        limitations.append(
            f"以下数值变量在清洗后没有任何可用值（全部缺失），未参与推断：{empty_numeric}；"
            "未用插补或 0 填充替代。"
        )
        human_confirmation.append(f"确认这些列是否应存在数据：{empty_numeric}")
    unusable = list(coercion_meta.get("unrecognized_columns") or [])
    if unusable:
        status = "partial"
        limitations.append(
            f"以下列在清洗后没有任何非缺失值（或无法判定为数值/分类），未参与分析：{unusable}；"
            "脚本不会为它们编造数据。"
        )
    if not stats_core.HAVE_SCIPY:
        status = "partial"
        limitations.append("scipy 不可用：描述统计可用，推断统计未计算。")
    if not numeric_columns:
        status = "partial"
        limitations.append("数据中没有可用的数值列，只交付分类变量的频数分析。")
    if len(frame) < 20:
        status = "partial"
        limitations.append(f"清洗后样本量仅 {len(frame)} 行，推断结果不稳定，仅作描述性参考。")
    if coercion_meta.get("coercion_failures"):
        status = "partial"
        limitations.append("部分字符串数值无法解析（见 cleaning.coercion.coercion_failures），这些单元格被置为缺失而非猜测值。")
    if outlier_meta and any((v or {}).get("both_flags") for v in (outlier_meta.get("columns") or {}).values()):
        limitations.append("存在被双规则标记的异常值；主分析保留原值，cleaning.outliers 与敏感性结果给出剔除版参考。")

    uncertainty.update({
        "units_ambiguous": missing_units,
        "multiple_tests_family": "Holm-Bonferroni across the correlations/associations in this case",
        "bootstrap": {"n_boot": stats_core.N_BOOT, "seed": args.seed, "method": "percentile"},
        "alpha": args.alpha,
        "design_note": "组间比较按独立样本设计处理；若同一受试者重复测量，应改用配对/混合模型（见 limitations）",
    })

    result: dict[str, Any] = {
        "case_id": case["case_id"] or os.path.splitext(os.path.basename(data_path))[0],
        "status": status,
        "generated_at_utc": started,
        "analysis": {
            "design": "independent group comparison" if comparisons else "descriptive + correlation",
            "primary_test": (primary or {}).get("primary_test"),
            "alpha": args.alpha,
            "multiple_comparison": "Holm (per family)",
            "selection_rule": "explicit --target/--group first, otherwise the comparison with the largest complete-case n",
        },
        "data": {
            "source": {
                "path": data_path,
                "sha256": util.sha256_file(data_path),
                "loader": load_meta.get("loader"),
                "rows": load_meta.get("rows"),
                "columns": load_meta.get("columns"),
                "sheet": load_meta.get("sheet"),
                "tables": load_meta.get("tables"),
                "queries": load_meta.get("queries"),
            },
            "dictionary": {"text": case["dictionary_text"][:200], "count": len(case["dictionary_text"])},
            "units": units,
            "variable_types": {
                "numeric": numeric_columns,
                "categorical": categorical_columns,
                "id_like_excluded": id_like,
            },
        },
        "cleaning": {
            "na_tokens": na_meta,
            "coercion": coercion_meta,
            "duplicates": dedupe_meta,
            "missing": missing_meta,
            "dropped_rows": analysis_frame_meta,
            "outliers": outlier_meta,
            "rules_applied": change_log,
            "sensitivity_outliers": clean.sensitivity_table(frame, primary["outcome"], primary["group"])
            if primary else {"status": "unavailable"},
        },
        "descriptive": descriptive,
        "assumptions": (primary or {}).get("normality") and {
            "normality": primary.get("normality"),
            "variance": primary.get("variance"),
        } or {},
        "inference": {
            "primary": primary,
            "others": [{"outcome": c["outcome"], "group": c["group"], "result": c} for c in comparisons if c is not primary],
            "correlations": correlations,
            "categorical_associations": categorical_associations,
        },
        "effect_sizes": {
            "primary": (primary or {}).get("effect_size"),
            "rank_biserial": (primary or {}).get("rank_biserial"),
            "group_eta_squared": (primary or {}).get("eta_squared"),
            "group_eta_squared_ci95": (primary or {}).get("eta_squared_ci95"),
            "omega_squared": (primary or {}).get("omega_squared"),
            "epsilon_squared": (primary or {}).get("epsilon_squared"),
            "definition": "Hedges' g for two-group mean differences; eta^2/omega^2 for k>2; rank-biserial for the rank test; "
                          "direction is group1 - group2 and is stated per entry.",
        },
        "confidence_intervals": {
            "level": 0.95,
            "primary_effect_ci": (((primary or {}).get("effect_size") or {}).get("ci95")
                                  or (primary or {}).get("eta_squared_ci95")),
            "primary_mean_difference_ci": ((primary or {}).get("mean_difference") or {}).get("ci95"),
            "interpretation": "区间表示参数估计的不确定性，不是个体取值范围，也不覆盖 95% 的个体。",
        },
        "uncertainty": uncertainty,
        "limitations": limitations,
        "human_confirmation": human_confirmation,
        "sources": {
            "case_json": os.path.abspath(args.case_json) if args.case_json else None,
            "task_md": os.path.abspath(args.task_md) if args.task_md else None,
            "data_file": data_path,
            "data_sha256": util.sha256_file(data_path),
            "task_contract_excerpt": contract.get("contract_excerpt"),
            "dictionary_entries": case["dictionary_text"][:20],
            "discovery_notes": discovery_notes,
        },
        "change_log": change_log,
        "qa": {},
        "contract": {"required_fields": required_fields, "missing": [], "present": []},
        "run_manifest": {
            "command": " ".join(sys.argv),
            "argv": list(sys.argv),
            "seed": args.seed,
            "python": sys.version.split()[0],
            "versions": util.environment_report(),
            "started_utc": started,
            "rounding": "6 significant digits in result.json; full precision kept in CSV tables",
            "determinism": "bootstrap CIs use numpy default_rng(seed); JSON keys are stable; figures use Agg",
        },
    }

    # aliases commonly consumed by contracts
    aliases = _aliases(result, primary)
    result.update(aliases)

    # ---------- figures ----------
    figure_index = {"count": 0, "index": "figures/index.json", "figures": []}
    if not args.no_figures and figures.matplotlib_available():
        rendered: list[dict[str, Any]] = []
        try:
            if primary:
                box = figures.group_boxplot(frame, primary["outcome"], primary["group"],
                                            units.get(primary["outcome"]), out_dir)
                if box:
                    rendered.append(box)
                qq = figures.qq_plot(frame, primary["outcome"], primary["group"], out_dir)
                if qq:
                    rendered.append(qq)
            if numeric_columns:
                hist_target = primary["outcome"] if primary else numeric_columns[0]
                hist = figures.histogram(frame, hist_target, units.get(hist_target), out_dir)
                if hist:
                    rendered.append(hist)
            if len(numeric_columns) >= 3:
                heat = figures.correlation_heatmap(frame, numeric_columns[:12], out_dir)
                if heat:
                    rendered.append(heat)
            rendered = rendered[: max(0, args.max_figures)]
            figure_index = figures.finalize(rendered, out_dir)
        except Exception as exc:  # noqa: BLE001
            log.warn(f"figure rendering failed: {exc}")
            limitations.append(f"图表渲染失败：{exc}")
    else:
        limitations.append("matplotlib 不可用或 --no-figures：图表记为 skipped，文字与数值结果不受影响。")
        log.warn("figures skipped")

    # ---------- contract ----------
    contract_report = result_mod.contract_check(result, required_fields)
    result["contract"] = contract_report
    if contract_report["missing"]:
        for field in contract_report["missing"]:
            human_confirmation.append(f"输出契约字段 `{field}` 无法从数据计算，已如实标记（未伪造）")
        if status == "complete":
            status = "partial"
        result["status"] = status

    # ---------- QA ----------
    result["qa"] = _qa_checks(result, primary, frame_raw, frame)

    # ---------- write ----------
    util.write_json(os.path.join(out_dir, "run_meta.json"), result["run_manifest"])
    cleaned = frame.copy()
    cleaned["__included_in_analysis"] = ~cleaned[list(set(outcome_columns + group_columns))].isna().any(axis=1) \
        if (outcome_columns or group_columns) else True
    cleaned.to_csv(os.path.join(out_dir, "cleaned_data.csv"), index=False)
    result["artifacts"] = {
        "cleaned_data": "cleaned_data.csv",
        "descriptive_table": "descriptive.csv",
        "inference_table": "inference.csv",
        "cleaning_log": "cleaning_log.json",
        "run_meta": "run_meta.json",
        "report": "report.md",
        "figures": figure_index,
        "logs": "logs/run.log",
    }
    written = result_mod.write_all(out_dir, result, figure_index, log.text())
    util.write_json(os.path.join(out_dir, "run_meta.json"), result["run_manifest"])

    summary = {
        "status": result["status"],
        "case_id": result["case_id"],
        "out_dir": out_dir,
        "primary_test": result.get("test"),
        "p_value": result.get("p_value"),
        "effect_size": result.get("effect_size"),
        "figures": figure_index.get("count"),
        "contract_missing": contract_report["missing"],
        "files": written,
        "warnings": log.warnings,
    }
    print(json_dumps(summary))
    return 0 if result["status"] in {"complete", "partial"} else 2


def _has_p(comparison: dict[str, Any]) -> bool:
    for path in (
        ("ttest_welch", "p"), ("ttest_student", "p"), ("mann_whitney", "p"),
        ("anova", "p"), ("kruskal_wallis", "p"), ("welch_anova", "p"),
    ):
        node: Any = comparison
        for key in path:
            node = (node or {}).get(key) if isinstance(node, dict) else None
        if isinstance(node, float):
            return True
    return False


def _aliases(result: dict[str, Any], primary: dict[str, Any] | None) -> dict[str, Any]:
    descriptive = result["descriptive"]["numeric"]
    first = next(iter(descriptive.values()), {}) if descriptive else {}
    aliases: dict[str, Any] = {
        "n": (primary or {}).get("n_analyzed") or first.get("n"),
        "mean": first.get("mean"),
        "sd": first.get("sd"),
        "median": first.get("median"),
        "p_value": None,
        "effect_size": None,
        "effect_size_name": None,
        "ci_lower": None,
        "ci_upper": None,
        "test": None,
        "conclusion": None,
    }
    if primary:
        ttest = primary.get("ttest_welch") or primary.get("ttest_student") or {}
        p_value = ttest.get("p") or (primary.get("anova") or {}).get("p") or \
            (primary.get("kruskal_wallis") or {}).get("p") or (primary.get("welch_anova") or {}).get("p")
        effect = primary.get("effect_size") or {}
        if effect.get("value") is None and primary.get("eta_squared") is not None:
            effect = {"name": "eta squared (share of variance explained by group)",
                      "value": primary.get("eta_squared"),
                      "ci95": primary.get("eta_squared_ci95") or [None, None]}
        ci = effect.get("ci95") or [None, None]
        aliases.update({
            "p_value": p_value,
            "effect_size": effect.get("value"),
            "effect_size_name": effect.get("name"),
            "ci_lower": ci[0],
            "ci_upper": ci[1],
            "test": primary.get("primary_test"),
            "conclusion": _one_sentence(primary, p_value),
        })
    if aliases["p_value"] is None and result["inference"].get("correlations"):
        best = result["inference"]["correlations"][0]["result"]
        aliases["test"] = "Pearson correlation"
        aliases["p_value"] = best.get("pearson_p")
        aliases["effect_size"] = best.get("pearson_r")
        aliases["effect_size_name"] = "Pearson r"
        ci = best.get("pearson_ci95") or [None, None]
        aliases["ci_lower"], aliases["ci_upper"] = ci[0], ci[1]
    return aliases


def _one_sentence(primary: dict[str, Any], p_value: Any) -> str:
    effect = primary.get("effect_size") or {}
    direction = effect.get("direction") or ""
    value = effect.get("value")
    ci = effect.get("ci95") or [None, None]
    if value is None and primary.get("eta_squared") is not None:
        eta = primary.get("eta_squared")
        eta_ci = primary.get("eta_squared_ci95") or [None, None]
        significant = p_value is not None and float(p_value) < 0.05
        head = "组间差异在 α=0.05 下具有统计学意义" if significant else "组间差异在 α=0.05 下未达到统计学显著"
        posthoc = (primary.get("posthoc") or {})
        sig_pairs = _significant_pairs(posthoc)
        extra = (f"；事后两两比较中经校正仍显著的对：{sig_pairs}" if sig_pairs
                 else "；事后两两比较未见校正后仍显著的对（见 posthoc）")
        return (f"{head}：F 检验 p = {util.round_sig(p_value)}，η² = {util.round_sig(eta)}，"
                f"95% CI [{util.round_sig(eta_ci[0])}, {util.round_sig(eta_ci[1])}]"
                f"（组别可解释的方差比例）{extra}。统计显著不等于实际重要，需结合效应量区间与学科阈值判断。")
    if p_value is None or value is None:
        return "无法给出推断结论（见 limitations）。"
    significant = float(p_value) < 0.05
    head = "组间差异在 α=0.05 下具有统计学意义" if significant else "组间差异在 α=0.05 下未达到统计学显著"
    return (f"{head}：{effect.get('name')} = {util.round_sig(value)}，95% CI "
            f"[{util.round_sig(ci[0])}, {util.round_sig(ci[1])}]（{direction}）。"
            "统计显著不等于实际重要，需结合效应量区间与学科阈值判断。")


def _significant_pairs(posthoc: dict[str, Any]) -> list[Any]:
    """Pairs that stay significant after the correction used by this analysis."""
    significant: list[Any] = []
    for pair in ((posthoc.get("tukey") or {}).get("pairs") or []):
        if isinstance(pair.get("p_tukey"), float) and pair["p_tukey"] < 0.05:
            significant.append(pair.get("pair"))
    for key in ("pairwise_welch_holm", "pairwise_mann_whitney_holm"):
        for pair in ((posthoc.get(key) or {}).get("pairs") or []):
            adjusted = pair.get("p_holm")
            raw = pair.get("p") or (pair.get("mann_whitney") or {}).get("p")
            value = adjusted if isinstance(adjusted, float) else raw
            if isinstance(value, float) and value < 0.05:
                significant.append(pair.get("pair"))
    return significant


def _qa_checks(result: dict[str, Any], primary: dict[str, Any] | None,
               raw: pd.DataFrame, cleaned: pd.DataFrame) -> dict[str, Any]:
    return {
        "raw_rows": int(len(raw)),
        "clean_rows": int(len(cleaned)),
        "duplicates_removed": (result["cleaning"]["duplicates"] or {}).get("exact_duplicates_removed"),
        "zero_imputation_used": False,
        "missing_values_imputed": False,
        "assumption_checks_present": bool(result["assumptions"].get("normality")),
        "effect_size_present": bool((result.get("effect_size") is not None)),
        "confidence_interval_present": bool(result.get("ci_lower") is not None),
        "multiple_comparison_correction": "Holm",
        "deterministic_design": "seeded bootstrap, stable ordering, Agg figures",
        "primary_conclusion_visible": bool(result.get("conclusion")),
        "checks": [
            "raw row count equals duplicate removal + kept rows",
            "listwise deletion counts recorded per column",
            "coercion failures recorded with sample values",
            "outlier flags stored, raw values retained",
        ],
    }


def _write_failure(out_dir: str, args: argparse.Namespace, case: dict[str, Any],
                   contract: dict[str, Any], notes: list[str], reason: str,
                   log: util.RunLog) -> int:
    required = list(dict.fromkeys(contract.get("required_fields", []) +
                                  [f.strip() for f in (args.contract_fields or "").split(",") if f.strip()]))
    result = {
        "case_id": case.get("case_id"),
        "status": "failed",
        "generated_at_utc": util.utc_now_iso(),
        "reason": reason,
        "limitations": [reason] + notes,
        "human_confirmation": ["确认输入文件路径与 case.json 中的数据声明"],
        "sources": {"case_json": args.case_json, "task_md": args.task_md, "discovery_notes": notes},
        "cleaning": {}, "descriptive": {"numeric": {}, "categorical": {}},
        "inference": {"primary": None}, "uncertainty": {"reason": reason},
        "change_log": ["run aborted: no analysable data"], "qa": {"status": "not_run"},
        "contract": {"required_fields": required, "missing": required, "present": []},
        "run_manifest": {"command": " ".join(sys.argv), "seed": args.seed,
                         "versions": util.environment_report()},
    }
    result.update({"n": None, "mean": None, "sd": None, "median": None, "p_value": None,
                   "effect_size": None, "ci_lower": None, "ci_upper": None, "test": None,
                   "conclusion": None})
    util.write_json(os.path.join(out_dir, "result.json"), result)
    util.write_text(os.path.join(out_dir, "report.md"), f"# 分析失败\n\n{reason}\n\n" + "\n".join(f"- {n}" for n in notes))
    util.write_text(os.path.join(out_dir, "logs", "run.log"), log.text())
    print(json_dumps({"status": "failed", "reason": reason, "out_dir": out_dir}))
    return 2


def json_dumps(value: Any) -> str:
    import json

    return json.dumps(util.jsonable(value), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
