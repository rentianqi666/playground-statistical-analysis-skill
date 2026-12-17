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
import re
import sqlite3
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
    parser.add_argument("--alpha", type=float, default=0.05,
                        help="significance level used for normality/variance checks and conclusions")
    parser.add_argument("--contract-fields", default=None,
                        help="comma-separated extra required fields for result.json")
    parser.add_argument("--contract-file", default=None,
                        help="explicit standalone output-contract document (.json/.md/.txt/.yaml)")
    parser.add_argument("--missing-codes", default=None,
                        help="comma-separated extra missing/sentinel tokens (in addition to those in case.json)")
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
    if not (0 < args.alpha < 1):
        args.alpha = 0.05
    stats_core.ALPHA = args.alpha  # tests and decisions read this module constant at call time
    log = util.RunLog()
    out_dir = os.path.abspath(args.out)
    util.ensure_dir(out_dir)
    started = util.utc_now_iso()

    # Harness input discovery: fall back to /input defaults when the caller passes no paths.
    input_discovery: dict[str, Any] = {"case_json": None, "task_md": None, "attempts": [
        "/input/case.json", "case.json", "/input/task.md", "task.md", "/app/work/task.md"]}
    if not args.case_json:
        for candidate in ("/input/case.json", "case.json"):
            if os.path.isfile(candidate):
                args.case_json = candidate
                input_discovery["case_json"] = os.path.abspath(candidate)
                break
    if not args.task_md:
        for candidate in ("/input/task.md", "task.md", "/app/work/task.md"):
            if os.path.isfile(candidate):
                args.task_md = candidate
                input_discovery["task_md"] = os.path.abspath(candidate)
                break

    case = io_data.parse_case_json(args.case_json)
    task_text = util.read_text(args.task_md) if (args.task_md and os.path.isfile(args.task_md)) else None
    contract = io_data.parse_task_md(task_text)
    contract_roots: list[str] = []
    if args.case_json:
        contract_roots.append(os.path.dirname(os.path.abspath(args.case_json)))
    if args.task_md:
        contract_roots.append(os.path.dirname(os.path.abspath(args.task_md)))
    contract_roots.extend(["/input", os.path.join("/app", "work"), os.getcwd()])
    if args.contract_file:
        contract_files = [os.path.abspath(args.contract_file)] if os.path.isfile(args.contract_file) else []
        if not contract_files:
            log.warn(f"explicit --contract-file not found: {args.contract_file}")
    else:
        contract_files = io_data.discover_contract_files(contract_roots, case)
    contract_conflict_note: str | None = None
    if len(contract_files) > 1:
        contract_conflict_note = (
            "发现多个 output_contract 候选文件：" + "；".join(contract_files) +
            "；已按固定优先级（case/task 目录 → /input → /app/work → 当前目录）使用第一个 "
            + contract_files[0] + "，其余仅记录不合并，请确认是否应改用其它文件。"
        )
        log.warn(contract_conflict_note)
    contract_doc: dict[str, Any] = {"required_fields": [], "optional_fields": [],
                                    "source_kind": None, "notes": []}
    if contract_files:
        contract_doc = io_data.parse_contract_document(util.read_text(contract_files[0]))
        contract_doc["candidate_files"] = contract_files
        if contract_conflict_note:
            contract_doc["notes"] = list(contract_doc.get("notes") or []) + [contract_conflict_note]
        input_discovery["contract_files"] = contract_files
        log.info(f"output_contract file found: {contract_files[0]} "
                 f"({contract_doc.get('source_kind')}) required={contract_doc.get('required_fields', [])[:20]}")
    else:
        input_discovery["contract_files"] = []
    extra_fields = [f.strip() for f in (args.contract_fields or "").split(",") if f.strip()]
    required_fields = list(dict.fromkeys(
        list(case.get("contract_fields") or []) + contract["required_fields"]
        + list(contract_doc.get("required_fields") or []) + extra_fields
    ))
    optional_fields = list(dict.fromkeys(
        [f for f in (case.get("contract_optional_fields") or []) if f not in required_fields] +
        [f for f in (contract.get("optional_fields") or []) if f not in required_fields] +
        [f for f in (contract_doc.get("optional_fields") or []) if f not in required_fields]
    ))
    missing_codes: Any = case.get("missing_codes")
    cli_missing_codes = [t.strip() for t in (args.missing_codes or "").split(",") if t.strip()]
    if cli_missing_codes:
        if isinstance(missing_codes, dict):
            missing_codes = {**missing_codes, "__all__": cli_missing_codes}
        elif missing_codes:
            missing_codes = list(dict.fromkeys(list(missing_codes) + cli_missing_codes))
        else:
            missing_codes = cli_missing_codes

    log.info(f"case.json found={case['found']} path={args.case_json} case_id={case['case_id']}")
    log.info(f"task.md found={bool(task_text)} path={args.task_md}")
    log.info(f"contract documents: {contract_files}")
    log.info(f"contract required={required_fields[:20]} optional={optional_fields[:20]}")
    log.info(f"output dir: {out_dir}")
    log.info(f"seed={args.seed} alpha={args.alpha} missing_codes={missing_codes}")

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
        frame_raw, load_meta = io_data.load_table(data_path, sql=args.sql, task_text=task_text)
        log.info(f"loaded {load_meta.get('rows')} rows from {data_path} via {load_meta.get('loader')}")
    except Exception as exc:  # noqa: BLE001
        log.warn(f"load failed: {exc}")
        if data_path.lower().endswith((".db", ".sqlite", ".sqlite3")):
            return _write_sqlite_partial(out_dir, args, case, contract, data_path, args.sql,
                                         str(exc), log)
        return _write_failure(out_dir, args, case, contract, [str(exc)],
                              f"数据加载失败（load failed）: {exc}", log)

    if load_meta.get("loader") == "sqlite":
        log.info(f"sqlite tables: {[t.get('table') for t in load_meta.get('tables', [])]}")
        log.info(f"sqlite table selection: {load_meta.get('table_selection')} "
                 f"candidates={load_meta.get('table_candidates')}")
        for query in load_meta.get("queries", []):
            log.info(f"sql executed: {query.get('sql')}")

    # ---------- clean ----------
    frame = frame_raw.copy()
    frame, na_meta = clean.normalize_na(frame, extra_tokens=missing_codes)
    frame, coercion_meta = clean.coerce_columns(frame)
    frame_pre_dedupe = frame.copy()  # kept for the "duplicates kept" sensitivity table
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
    id_name_re = re.compile(
        r"(^id$|_id$|^id_|subject|sample|record|patient|participant|编号|序号|index$)", re.I)
    id_like_numeric = [
        str(column) for column in numeric_columns
        if id_name_re.search(str(column))
        and frame[column].dropna().astype(str).nunique() / max(len(frame), 1) > 0.9
    ]
    if id_like_numeric:
        id_like.extend(id_like_numeric)
    if id_like:
        log.info(f"id-like columns excluded from grouping: {id_like}")

    # numeric columns whose NAME says they are categorical (e.g. Wine class = 0/1/2)
    group_like_numeric: list[str] = []
    semantic_group_re = re.compile(
        r"(group|class|category|cat|species|label|type|code|sex|arm|cohort|treatment|condition)",
        re.I,
    )
    for column in numeric_columns:
        if column in id_like:
            continue
        if not semantic_group_re.search(str(column)):
            continue
        non_null = frame[column].dropna()
        levels = non_null.astype(str).nunique() if len(non_null) else 0
        if 2 <= levels <= MAX_GROUP_LEVELS:
            group_like_numeric.append(str(column))
    if group_like_numeric:
        log.info(f"numeric columns treated as categorical grouping candidates by name: {group_like_numeric}")

    duplicate_ids = clean.duplicate_id_report(frame, id_like)
    if duplicate_ids:
        log.info(f"duplicate identifiers: {duplicate_ids}")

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
    # Explicit --group / --target always win. Automatic role detection is a fallback, and a
    # numeric-coded class/group column is only used as a grouping variable when task.md names
    # it (metadata-driven); it is never guessed merely because it is low-cardinality.
    task_lower = (task_text or "").lower()

    def _column_mentioned(column: str) -> bool:
        tokens = [t for t in re.split(r"[^a-zA-Z0-9]+", str(column).lower()) if len(t) >= 3]
        return bool(tokens) and any(t in task_lower for t in tokens)

    group_like_in_task = [c for c in group_like_numeric if task_text and _column_mentioned(c)]
    if group_like_in_task:
        log.info(f"numeric-coded grouping columns named in task.md: {group_like_in_task}")
    explicit_group = args.group if args.group and args.group in frame.columns else None
    if explicit_group:
        group_columns = [explicit_group]
        group_source = "explicit"
    else:
        group_columns = [c for c in categorical_columns] + [c for c in group_like_in_task]
        if group_like_in_task and categorical_columns:
            group_source = "task.md+inferred_categorical"
        elif group_like_in_task:
            group_source = "task.md"
        elif categorical_columns:
            group_source = "inferred_categorical"
        else:
            group_source = "none"
    if args.target and args.target in frame.columns:
        outcome_columns = [args.target]
        target_source = "explicit"
    else:
        skip_as_outcome = set(id_like) | set(group_like_in_task)
        if explicit_group:
            skip_as_outcome.add(explicit_group)
        outcome_columns = [c for c in numeric_columns if c not in skip_as_outcome]
        target_source = "inferred_numeric"
    group_columns = [c for c in group_columns if c not in outcome_columns and c in frame.columns]

    limitations: list[str] = []
    human_confirmation: list[str] = []
    uncertainty: dict[str, Any] = {}
    if contract_conflict_note:
        limitations.append(contract_conflict_note)
        human_confirmation.append(
            "确认多个 output_contract 候选文件应以哪一个为准：" + "；".join(contract_files)
        )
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

    # ---------- paired design (explicit, never silent) ----------
    paired_mode = bool(args.paired)
    paired_result: dict[str, Any] | None = None
    paired_error: str | None = None
    if paired_mode:
        if not (args.pair_col and args.target and args.paired_with):
            paired_error = "--paired 需要同时给出 --pair-col、--target 与 --paired-with"
        else:
            missing_cols = [c for c in (args.pair_col, args.target, args.paired_with) if c not in frame.columns]
            if missing_cols:
                paired_error = f"配对分析需要的列不存在：{missing_cols}"
            else:
                pair_frame = frame[[args.pair_col, args.target, args.paired_with]].dropna()
                repeated = int(pair_frame[args.pair_col].astype(str).duplicated().sum())
                if repeated:
                    limitations.append(
                        f"配对键 `{args.pair_col}` 有 {repeated} 行重复；已保留每个键的首行，其余丢弃"
                    )
                    human_confirmation.append(f"确认重复的配对键（{args.pair_col}）应如何处理")
                    pair_frame = pair_frame.drop_duplicates(subset=[args.pair_col], keep="first")
                paired_result = stats_core.paired_test(
                    pair_frame[args.target], pair_frame[args.paired_with],
                    seed=args.seed, alpha=args.alpha)
                paired_result["outcome"] = args.target
                paired_result["paired_with"] = args.paired_with
                paired_result["pair_col"] = args.pair_col
                paired_result["n_analyzed"] = int(len(pair_frame))
                if paired_result.get("status") == "not_computable":
                    paired_error = paired_result.get("reason")
        if paired_error:
            limitations.append(f"配对分析未执行：{paired_error}")
            paired_mode = False
            paired_result = None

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
    comparison_attempted = bool(args.paired)

    for outcome in ([] if paired_mode else outcome_columns):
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
            comparison_attempted = True
            try:
                comparison = stats_core.compare_groups(arrays, list(arrays), seed=args.seed)
            except Exception as exc:  # noqa: BLE001
                log.warn(f"comparison {outcome}~{group} failed: {exc}")
                limitations.append(f"组间比较 {outcome} ~ {group} 计算失败：{exc}")
                continue
            comparison["outcome"] = outcome
            comparison["group"] = group
            comparison["n_analyzed"] = int(len(subset))
            comparison["group_source"] = (
                "explicit" if explicit_group and group == explicit_group
                else ("task.md" if group in group_like_in_task else "inferred_categorical")
            )
            comparison["target_source"] = target_source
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
        if not paired_mode:
            limitations.append("没有任何一组“数值结局 × 分组变量”能完成组间比较（样本量不足或变量类型不匹配）；"
                               "已改为描述统计 + 相关分析交付。")

    # global multiplicity: one family = every primary comparison + correlation + association
    global_entries: list[tuple[str, dict[str, Any], float]] = []
    for comp in comparisons:
        canonical = stats_core.primary_result(comp, alpha=args.alpha)
        if canonical.get("p_raw") is not None:
            global_entries.append(("comparison", comp, float(canonical["p_raw"])))
    if paired_result is not None:
        canonical = stats_core.primary_result(paired_result, alpha=args.alpha)
        if canonical.get("p_raw") is not None:
            global_entries.append(("paired", paired_result, float(canonical["p_raw"])))
    for item in correlations:
        value = item["result"].get("pearson_p")
        if value is not None:
            global_entries.append(("correlation", item, float(value)))
    for item in categorical_associations:
        value = item["result"].get("primary_p")
        if value is None:
            value = item["result"].get("p")
        if value is not None:
            global_entries.append(("association", item, float(value)))
    if global_entries:
        adjusted = stats_core.holm([entry[2] for entry in global_entries])
        for (_, reference, _), adjusted_p in zip(global_entries, adjusted):
            reference["p_global_holm"] = adjusted_p
    global_holm_summary = {
        "method": "Holm-Bonferroni across every primary comparison, correlation and categorical association in one case",
        "family_size": len(global_entries),
        "rule": "per-family Holm values are kept; p_global_holm is the cross-family correction for this case",
    }

    # ---------- primary result ----------
    primary = None
    if paired_mode and paired_result is not None:
        primary = paired_result
    if primary is None and args.target and args.group:
        for comparison in comparisons:
            if comparison["outcome"] == args.target and comparison["group"] == args.group:
                primary = comparison
                break
    if primary is None and comparisons:
        primary = sorted(comparisons, key=lambda c: (c.get("n_analyzed") or 0), reverse=True)[0]
    primary_canonical = stats_core.primary_result(primary, alpha=args.alpha)
    if primary is not None and primary.get("p_global_holm") is not None:
        primary_canonical["p_adjusted"] = primary.get("p_global_holm")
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
        "multiple_tests_family": "Holm-Bonferroni per family (post-hoc, correlations, associations) and one global "
                                 "family across every primary comparison in this case (p_global_holm)",
        "bootstrap": {"n_boot": stats_core.N_BOOT, "seed": args.seed, "method": "percentile"},
        "alpha": args.alpha,
        "design_note": ("配对设计（由 --paired + --pair-col 明确指定；按配对键对齐）" if paired_mode else
                        "组间比较按独立样本设计处理；若同一受试者重复测量，应改用 --paired/--pair-col（见 limitations）"),
        "zero_variance_groups": ((primary or {}).get("zero_variance") or {}).get("groups") or [],
    })

    result: dict[str, Any] = {
        "case_id": case["case_id"] or os.path.splitext(os.path.basename(data_path))[0],
        "status": status,
        "analysis_status": status,
        "contract_status": "pending",
        "generated_at_utc": started,
        "analysis": {
            "design": ("paired comparison" if paired_mode else
                       ("independent group comparison" if comparisons else "descriptive + correlation")),
            "primary_test": primary_canonical.get("test"),
            "alpha": args.alpha,
            "multiple_comparison": "Holm per family plus one global family per case (p_global_holm)",
            "selection_rule": "paired (explicit --paired) first; else explicit --target/--group; "
                              "else the comparison with the largest complete-case n",
            "paired": paired_mode,
            "parameter_sources": {"group": group_source, "target": target_source},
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
                "table_selection": load_meta.get("table_selection"),
                "table_candidates": load_meta.get("table_candidates"),
            },
            "dictionary": {"text": case["dictionary_text"][:200], "count": len(case["dictionary_text"])},
            "units": units,
            "variable_types": {
                "numeric": numeric_columns,
                "categorical": categorical_columns,
                "group_like_numeric": group_like_numeric,
                "group_like_used": group_like_in_task,
                "id_like_excluded": id_like,
            },
        },
        "cleaning": {
            "na_tokens": {**na_meta, "extra_missing_codes_from_dictionary_or_cli": missing_codes},
            "coercion": coercion_meta,
            "duplicates": {
                **dedupe_meta,
                "duplicate_ids": duplicate_ids,
                "sensitivity_kept_duplicates": _duplicate_sensitivity(frame_pre_dedupe, frame, primary),
            },
            "missing": missing_meta,
            "dropped_rows": analysis_frame_meta,
            "outliers": outlier_meta,
            "rules_applied": change_log,
            "sensitivity_outliers": (
                clean.sensitivity_table(frame, primary["outcome"], primary["group"])
                if primary and not paired_mode and primary.get("outcome") and primary.get("group")
                else {"status": "not_applicable" if paired_mode else "unavailable"}
            ),
        },
        "descriptive": descriptive,
        "assumptions": ({
            "normality": (primary or {}).get("normality"),
            "variance": (primary or {}).get("variance"),
            "zero_variance": (primary or {}).get("zero_variance"),
        } if primary else {}),
        "primary_result": primary_canonical,
        "inference": {
            "primary": primary,
            "primary_result": primary_canonical,
            "others": [{"outcome": c["outcome"], "group": c["group"], "result": c} for c in comparisons if c is not primary],
            "correlations": correlations,
            "categorical_associations": categorical_associations,
            "paired": paired_result,
            "global_holm": global_holm_summary,
        },
        "effect_sizes": {
            "primary": primary_canonical.get("effect_size"),
            "primary_name": (primary_canonical.get("effect_size") or {}).get("name"),
            "rank_biserial": (primary or {}).get("rank_biserial"),
            "group_eta_squared": (primary or {}).get("eta_squared"),
            "group_eta_squared_ci95": (primary or {}).get("eta_squared_ci95"),
            "omega_squared": (primary or {}).get("omega_squared"),
            "epsilon_squared": (primary or {}).get("epsilon_squared"),
            "epsilon_squared_ci95": (primary or {}).get("epsilon_squared_ci95"),
            "definition": "primary = the effect size bound to the primary test (Hedges' g for t-tests, "
                          "rank-biserial for Mann-Whitney/Wilcoxon, eta^2 for ANOVA/Welch ANOVA, "
                          "epsilon^2 for Kruskal-Wallis, Cohen's d_z for paired t); direction is stated per entry.",
        },
        "confidence_intervals": {
            "level": 0.95,
            "primary_effect_ci": primary_canonical.get("ci95"),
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
            "contract_sources": contract.get("contract_sources"),
            "contract_files": contract_files,
            "contract_document": {
                "source_kind": contract_doc.get("source_kind"),
                "required_fields": contract_doc.get("required_fields"),
                "optional_fields": contract_doc.get("optional_fields"),
                "candidate_files": contract_doc.get("candidate_files"),
                "notes": contract_doc.get("notes"),
            },
            "input_discovery": input_discovery,
            "missing_codes_used": missing_codes,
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
    aliases = _aliases(result, primary, primary_canonical, args.alpha,
                       allow_correlation_fallback=not comparison_attempted)
    result.update(aliases)
    result["results_by_test"] = _results_by_test(primary)
    if primary_canonical and primary_canonical.get("p_raw") is not None:
        n_primary = first_none((primary or {}).get("n_analyzed"), (primary or {}).get("n_pairs"))
        primary_canonical.setdefault("sample_size", n_primary)
        primary_canonical.setdefault("outcome", (primary or {}).get("outcome"))
        primary_canonical.setdefault("group", (primary or {}).get("group"))
        primary_canonical.setdefault("conclusion", aliases.get("conclusion_primary"))
        ci_obj = primary_canonical.get("ci95") or (primary_canonical.get("effect_size") or {}).get("ci95")
        primary_canonical.setdefault("ci_status", "computed" if ci_obj is not None else "not_computed")
    result["analysis"]["headline_mode"] = aliases.get("headline_mode")
    result["analysis"]["headline_note"] = (
        "top-level p_value/effect_size/test/conclusion are a complete legacy-compatibility "
        "headline (v1 order); the statistically selected primary analysis is in "
        "primary_result and the *_primary fields; legacy_result repeats the headline source."
    )

    # ---------- figures ----------
    figure_index = {"count": 0, "index": "figures/index.json", "figures": []}
    if not args.no_figures and figures.matplotlib_available():
        rendered: list[dict[str, Any]] = []
        try:
            if primary and not paired_mode and primary.get("group"):
                box = figures.group_boxplot(frame, primary["outcome"], primary["group"],
                                            units.get(primary["outcome"]), out_dir)
                if box:
                    box["purpose"] = "group_comparison"
                    box["selection_reason"] = "primary analysis compares groups; show the distribution per group"
                    rendered.append(box)
                qq = figures.qq_plot(frame, primary["outcome"], primary["group"], out_dir)
                if qq:
                    qq["purpose"] = "assumption_check"
                    qq["selection_reason"] = "normality assumption of the primary group comparison"
                    rendered.append(qq)
            if paired_mode and primary is not None:
                scatter = figures.scatter_pair(frame, primary["outcome"], primary.get("paired_with"),
                                               units.get(primary["outcome"]), out_dir,
                                               pair_col=primary.get("pair_col"))
                if scatter:
                    scatter["purpose"] = "paired_association"
                    scatter["selection_reason"] = "paired design; show the paired observations"
                    rendered.append(scatter)
            elif correlations and (primary is None or not primary.get("group")):
                top = max(correlations,
                          key=lambda item: abs(item["result"].get("pearson_r") or 0.0))
                scatter = figures.scatter_pair(frame, top["x"], top["y"], units.get(top["x"]), out_dir)
                if scatter:
                    scatter["purpose"] = "association"
                    scatter["selection_reason"] = "correlation is the primary/only inferential analysis"
                    rendered.append(scatter)
            if numeric_columns:
                hist_target = primary["outcome"] if primary else numeric_columns[0]
                hist = figures.histogram(frame, hist_target, units.get(hist_target), out_dir)
                if hist:
                    hist["purpose"] = "distribution"
                    hist["selection_reason"] = "describe the distribution of the primary variable"
                    rendered.append(hist)
            if len(numeric_columns) >= 3:
                heat = figures.correlation_heatmap(frame, numeric_columns[:12], out_dir)
                if heat:
                    heat["purpose"] = "correlation_overview"
                    heat["selection_reason"] = "overview of bivariate associations among numeric variables"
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
    # Contract completeness is tracked separately from the analysis status: a naming/alias
    # mismatch must not make an otherwise valid analysis look "partial" (and it must not be
    # hidden either - it is recorded in contract.missing / limitations).
    contract_report = result_mod.contract_check(result, required_fields, optional_fields)
    # The runtime contract requires the ORIGINAL output_contract field names to be present.
    # If a required field was matched only through a semantic alias, materialise that
    # original field at the top level (the value comes from the same source field).
    emitted_fields: list[str] = []
    for entry in contract_report.get("present") or []:
        field = entry.get("field")
        if (entry.get("match") in {"alias", "normalized"} and entry.get("value_present")
                and isinstance(field, str) and field not in result):
            result[field] = entry.get("value")
            emitted_fields.append(field)
    if emitted_fields:
        contract_report["emitted_from_alias"] = emitted_fields
    result["contract"] = contract_report
    if not required_fields:
        # No machine-readable contract was supplied: do not pretend it is complete.
        result["contract_status"] = "unknown"
    elif contract_report["missing"] or contract_report.get("type_issues"):
        result["contract_status"] = "partial"
    else:
        result["contract_status"] = "complete"
    if contract_report["missing"]:
        for field in contract_report["missing"]:
            human_confirmation.append(f"输出契约字段 `{field}` 无法从数据计算/匹配（已如实标记，未伪造）")
        limitations.append(
            "输出契约必填字段未匹配：" + ", ".join(contract_report["missing"]) +
            "；只影响 contract_status，不改变 analysis_status（详见 contract.missing / contract.mapped）。"
        )
    result["analysis_status"] = status
    result["status"] = status
    result["delivery_status"] = (
        "failed" if status == "failed"
        else ("partial" if status == "partial" or result["contract_status"] == "partial" else "complete")
    )

    # ---------- QA ----------
    result["qa"] = _qa_checks(result, primary, primary_canonical, frame_raw, frame, args.alpha,
                              comparison_attempted=comparison_attempted)
    audit_report = {
        "inputs": {
            "case_json": args.case_json,
            "task_md": args.task_md,
            "contract_files": contract_files,
            "data_file": data_path,
            "data_sha256": util.sha256_file(data_path),
        },
        "contract": result["contract"],
        "primary_result": primary_canonical,
        "legacy_result": result.get("legacy_result"),
        "headline_mode": result.get("headline_mode"),
        "qa": result["qa"],
        "status": result["status"],
        "analysis_status": result["analysis_status"],
        "contract_status": result["contract_status"],
        "delivery_status": result["delivery_status"],
        "limitations": limitations,
        "reproduce": {
            "command": f"python scripts/analyze.py --input {data_path} "
                       f"--group {args.group or ''} --target {args.target or ''} "
                       f"--out <new dir> --seed {args.seed} --alpha {args.alpha}",
            "seed": args.seed,
            "alpha": args.alpha,
        },
    }
    util.write_json(os.path.join(out_dir, "audit_report.json"), audit_report)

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
        "audit_report": "audit_report.json",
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
    return stats_core.primary_result(comparison).get("p_raw") is not None


def _aliases(result: dict[str, Any], primary: dict[str, Any] | None,
             canonical: dict[str, Any], alpha: float = 0.05,
             allow_correlation_fallback: bool = True) -> dict[str, Any]:
    """Two complete, internally consistent tracks:

    * top-level p_value/effect_size/test/ci/conclusion = the legacy-compatibility headline
      (v1 selection order). All five fields come from the SAME selected legacy test;
    * primary_result / *_primary = the statistically selected primary analysis;
    * legacy_result / *_legacy = the complete legacy headline object;
    * Pearson correlation is used only when NO group/paired analysis was attempted
      (pure descriptive/correlation case).
    """
    descriptive = result["descriptive"]["numeric"]
    first = next(iter(descriptive.values()), {}) if descriptive else {}
    n_value = first_none((primary or {}).get("n_analyzed"), (primary or {}).get("n_pairs"))
    correlations = result["inference"].get("correlations") or []
    legacy = _legacy_fields(primary, correlations, allow_correlation_fallback)
    legacy_conclusion = _legacy_conclusion(legacy, alpha) if legacy.get("p_value") is not None else None
    legacy["conclusion"] = legacy_conclusion
    legacy_sample = n_value
    if legacy.get("source") == "correlation" and correlations:
        legacy_sample = correlations[0]["result"].get("n", n_value)
    legacy_payload = None
    if legacy.get("p_value") is not None:
        legacy_payload = {
            "test": legacy.get("test"),
            "p_raw": legacy.get("p_value"),
            "effect_size": {"name": legacy.get("effect_size_name"),
                            "value": legacy.get("effect_size"),
                            "ci95": [legacy.get("ci_lower"), legacy.get("ci_upper")]},
            "ci95": [legacy.get("ci_lower"), legacy.get("ci_upper")],
            "ci_status": ("computed" if (legacy.get("ci_lower") is not None
                                         or legacy.get("ci_upper") is not None) else "not_computed"),
            "sample_size": legacy_sample,
            "outcome": (primary or {}).get("outcome"),
            "group": (primary or {}).get("group"),
            "conclusion": legacy_conclusion,
            "source": legacy.get("source"),
            "selection_rule": "v1 compatibility order: Welch t / Student t -> one-way ANOVA -> "
                              "Kruskal-Wallis -> Welch ANOVA; Pearson only if no primary analysis "
                              "was attempted",
            "note": "legacy compatibility headline; primary_result is the statistically selected analysis",
        }
    aliases: dict[str, Any] = {
        "n": n_value if n_value is not None else first.get("n"),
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
        # explicit primary-test track (same source as p_value / effect_size / test)
        "p_value_primary": None,
        "effect_size_primary": None,
        "effect_name_primary": None,
        "test_primary": None,
        # v1 compatibility / comparison track (NOT used for the primary conclusion)
        "p_value_legacy": legacy["p_value"],
        "effect_size_legacy": legacy["effect_size"],
        "effect_size_legacy_name": legacy["effect_size_name"],
        "ci_lower_legacy": legacy["ci_lower"],
        "ci_upper_legacy": legacy["ci_upper"],
        "test_legacy": legacy["test"],
        "headline_mode": None,
        "legacy_result": legacy_payload,
        "conclusion_primary": None,
        "conclusion_legacy": legacy_conclusion,
    }
    if canonical and canonical.get("p_raw") is not None:
        effect = canonical.get("effect_size") or {}
        ci = canonical.get("ci95") or [None, None]
        aliases.update({
            "p_value_primary": canonical.get("p_raw"),
            "effect_size_primary": effect.get("value"),
            "effect_name_primary": effect.get("name"),
            "test_primary": canonical.get("test"),
            "conclusion_primary": _one_sentence(primary, canonical, alpha),
        })
        if legacy.get("p_value") is None:
            aliases.update({
                "p_value": canonical.get("p_raw"),
                "effect_size": effect.get("value"),
                "effect_size_name": effect.get("name"),
                "ci_lower": ci[0] if len(ci) == 2 else None,
                "ci_upper": ci[1] if len(ci) == 2 else None,
                "test": canonical.get("test"),
                "conclusion": aliases.get("conclusion_primary"),
                "headline_mode": "primary",
            })
    elif allow_correlation_fallback and correlations:
        best = correlations[0]["result"]
        ci = best.get("pearson_ci95") or [None, None]
        aliases.update({
            "test": "Pearson correlation",
            "test_primary": "Pearson correlation",
            "p_value": best.get("pearson_p"),
            "p_value_primary": best.get("pearson_p"),
            "effect_size": best.get("pearson_r"),
            "effect_size_primary": best.get("pearson_r"),
            "effect_size_name": "Pearson r",
            "effect_name_primary": "Pearson r",
            "ci_lower": ci[0],
            "ci_upper": ci[1],
            "conclusion": legacy_conclusion,
            "conclusion_primary": legacy_conclusion,
        })
    # Top-level headline = complete legacy test (consistent test/p/effect/CI/conclusion),
    # except that the v1 Pearson fallback is promoted only when no primary analysis was
    # attempted (pure correlation case).
    legacy_source = legacy.get("source")
    can_promote_legacy = (
        legacy.get("p_value") is not None
        and (legacy_source != "correlation" or allow_correlation_fallback)
    )
    if can_promote_legacy:
        aliases.update({
            "p_value": legacy.get("p_value"),
            "effect_size": legacy.get("effect_size"),
            "effect_size_name": legacy.get("effect_size_name"),
            "ci_lower": legacy.get("ci_lower"),
            "ci_upper": legacy.get("ci_upper"),
            "test": legacy.get("test"),
            "conclusion": legacy_conclusion,
            "headline_mode": "correlation" if legacy.get("source") == "correlation" else "legacy_compat",
        })
    elif canonical and canonical.get("p_raw") is not None and aliases.get("p_value") is None:
        effect = canonical.get("effect_size") or {}
        ci = canonical.get("ci95") or [None, None]
        aliases.update({
            "p_value": canonical.get("p_raw"),
            "effect_size": effect.get("value"),
            "effect_size_name": effect.get("name"),
            "ci_lower": ci[0] if len(ci) == 2 else None,
            "ci_upper": ci[1] if len(ci) == 2 else None,
            "test": canonical.get("test"),
            "conclusion": aliases.get("conclusion_primary"),
            "headline_mode": "primary",
        })
    elif aliases.get("test_primary") == "Pearson correlation":
        aliases["headline_mode"] = "correlation"
    return aliases


def _legacy_fields(primary: dict[str, Any] | None,
                   correlations: list[dict[str, Any]],
                   allow_corr_fallback: bool = True) -> dict[str, Any]:
    """v1 top-level selection (Welch -> Student -> ANOVA -> Kruskal -> Welch ANOVA, then
    Pearson fallback). Every value comes from one selected test; promotion to the
    top-level headline is decided by _aliases()."""
    out: dict[str, Any] = {"p_value": None, "effect_size": None, "effect_size_name": None,
                           "ci_lower": None, "ci_upper": None, "test": None, "source": None}
    if primary:
        candidates = [
            ("ttest_welch", primary.get("ttest_welch") or {},
             _legacy_test_label(primary, "ttest_welch")),
            ("ttest_student", primary.get("ttest_student") or {},
             _legacy_test_label(primary, "ttest_student")),
            ("anova", primary.get("anova") or {}, _legacy_test_label(primary, "anova")),
            ("kruskal_wallis", primary.get("kruskal_wallis") or {},
             _legacy_test_label(primary, "kruskal_wallis")),
            ("welch_anova", primary.get("welch_anova") or {},
             _legacy_test_label(primary, "welch_anova")),
        ]
        for source, node, label in candidates:
            if isinstance(node, dict) and node.get("p") is not None:
                out["p_value"] = node.get("p")
                out["test"] = label
                out["source"] = source
                break
        if out["p_value"] is not None:
            effect = primary.get("effect_size") or {}
            if effect.get("value") is not None:
                out["effect_size"] = effect.get("value")
                out["effect_size_name"] = effect.get("name")
                ci = effect.get("ci95") or [None, None]
                out["ci_lower"], out["ci_upper"] = ci[0], ci[1]
            elif primary.get("eta_squared") is not None:
                out["effect_size"] = primary.get("eta_squared")
                out["effect_size_name"] = "eta squared (share of variance explained by group)"
                ci = primary.get("eta_squared_ci95") or [None, None]
                out["ci_lower"], out["ci_upper"] = ci[0], ci[1]
    # The legacy track always records what the v1 selection would have produced (including
    # its Pearson fallback); whether it may be promoted to the TOP-LEVEL headline is decided
    # in _aliases() so a failed group/paired analysis never silently becomes Pearson.
    if out["p_value"] is None and correlations:
        best = correlations[0]["result"]
        out["p_value"] = best.get("pearson_p")
        out["effect_size"] = best.get("pearson_r")
        out["effect_size_name"] = "Pearson r"
        ci = best.get("pearson_ci95") or [None, None]
        out["ci_lower"], out["ci_upper"] = ci[0], ci[1]
        out["test"] = "Pearson correlation"
        out["source"] = "correlation"
    return out


def _legacy_test_label(primary: dict[str, Any], source: str) -> str:
    """A label that names the SAME test whose p is selected for the legacy headline."""
    primary_test = str(primary.get("primary_test") or "")
    if source == "ttest_welch":
        if primary_test.startswith("Welch t"):
            return primary_test
        return "Welch t-test (Welch-Satterthwaite df; legacy reference)"
    if source == "ttest_student":
        if primary_test.startswith("Student t"):
            return primary_test
        return "Student t-test (equal variances; legacy reference)"
    if source == "anova":
        if primary_test.startswith("one-way ANOVA"):
            return primary_test
        return "one-way ANOVA (normal in all groups, equal variances) + Tukey HSD"
    if source == "kruskal_wallis":
        if primary_test.startswith("Kruskal-Wallis"):
            return primary_test
        return "Kruskal-Wallis (normality rejected) + pairwise Mann-Whitney with Holm"
    if source == "welch_anova":
        if primary_test.startswith("Welch ANOVA"):
            return primary_test
        return "Welch ANOVA (normal in all groups, unequal variances) + pairwise Welch with Holm"
    return primary_test or "legacy test"


def _legacy_conclusion(legacy: dict[str, Any], alpha: float = 0.05) -> str:
    """Conclusion sentence for the complete legacy headline (test/p/effect/CI same source)."""
    p_value = legacy.get("p_value")
    if p_value is None:
        return "无法给出 legacy 推断结论（见 limitations）。"
    test = legacy.get("test") or "legacy test"
    significant = float(p_value) < alpha
    head = ("在 α=%.2g 下具有统计学意义" % alpha) if significant else ("在 α=%.2g 下未达到统计学显著" % alpha)
    effect_name = legacy.get("effect_size_name") or "效应量"
    value = legacy.get("effect_size")
    ci = [legacy.get("ci_lower"), legacy.get("ci_upper")]
    if value is not None:
        effect_text = (f"{effect_name} = {util.round_sig(value)}，95% CI "
                       f"[{util.round_sig(ci[0])}, {util.round_sig(ci[1])}]")
    else:
        effect_text = f"{effect_name} 不可计算"
    return (f"{head}（{test}）：p = {util.round_sig(p_value)}，{effect_text}。"
            "这是顶层 legacy 兼容口径的完整结果；统计显著不等于实际重要，"
            "需结合效应量区间与学科阈值判断；主检验结果见 primary_result。")


def _results_by_test(primary: dict[str, Any] | None) -> dict[str, Any]:
    """All test results that were actually computed for the primary comparison."""
    if not primary:
        return {}
    out: dict[str, Any] = {}
    for key in ("ttest_welch", "ttest_student", "mann_whitney", "anova", "welch_anova",
                "kruskal_wallis", "paired_t", "wilcoxon"):
        node = primary.get(key)
        if isinstance(node, dict) and node.get("status") != "not_computable":
            out[key] = node
    return out


def first_none(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def _one_sentence(primary: dict[str, Any] | None, canonical: dict[str, Any],
                  alpha: float = 0.05) -> str:
    primary = primary or {}
    if canonical.get("status") == "not_computable" or canonical.get("p_raw") is None:
        return "无法给出推断结论（见 limitations）。"
    p_value = canonical.get("p_raw")
    effect = canonical.get("effect_size") or {}
    value = effect.get("value")
    ci = canonical.get("ci95") or effect.get("ci95") or [None, None]
    name = str(canonical.get("test") or "")
    significant = float(p_value) < alpha
    head = ("在 α=%.2g 下具有统计学意义" % alpha) if significant else ("在 α=%.2g 下未达到统计学显著" % alpha)
    effect_name = effect.get("name") or "效应量"
    if value is not None:
        effect_text = (f"{effect_name} = {util.round_sig(value)}，95% CI "
                       f"[{util.round_sig(ci[0])}, {util.round_sig(ci[1])}]")
    else:
        effect_text = f"{effect_name} 不可计算"
    stat_text = ""
    if canonical.get("statistic") is not None:
        stat_name = canonical.get("statistic_name") or "统计量"
        stat_text = (f"{stat_name} = {util.round_sig(canonical.get('statistic'))}，"
                     f"p = {util.round_sig(p_value)}，")
    tail = "统计显著不等于实际重要，需结合效应量区间与学科阈值判断。"
    if name.startswith("Mann-Whitney"):
        return (f"{head}：{stat_text}{effect_text}（{effect.get('direction') or '秩分布差异'}；"
                "Mann-Whitney 检验的是分布/秩差异，只有在分布形状相近时才可谨慎解释为中位数差异）。" + tail)
    if name.startswith("Kruskal-Wallis"):
        sig_pairs = _significant_pairs(primary.get("posthoc") or {}, alpha)
        extra = (f"；事后两两比较（Holm）仍显著的对：{sig_pairs}" if sig_pairs
                 else "；事后两两比较未见校正后仍显著的对（见 posthoc）")
        return (f"{head}：{stat_text}{effect_text}（Kruskal-Wallis 检验的是多组秩分布差异）{extra}。" + tail)
    if name.startswith(("Wilcoxon", "paired t")):
        return (f"{head}：配对分析 {stat_text}{effect_text}"
                f"（{effect.get('direction') or '配对差方向见 effect_size'}）。" + tail)
    if "ANOVA" in name:
        sig_pairs = _significant_pairs(primary.get("posthoc") or {}, alpha)
        extra = (f"；事后两两比较中校正后仍显著的对：{sig_pairs}" if sig_pairs
                 else "；事后两两比较未见校正后仍显著的对（见 posthoc）")
        return (f"{head}：{stat_text}{effect_text}（组别可解释的方差比例）{extra}。" + tail)
    return (f"{head}：{stat_text}{effect_text}"
            f"（{effect.get('direction') or canonical.get('estimand') or ''}）。" + tail)


def _significant_pairs(posthoc: dict[str, Any], alpha: float = 0.05) -> list[Any]:
    """Pairs that stay significant after the correction used by this analysis."""
    significant: list[Any] = []
    for pair in ((posthoc.get("tukey") or {}).get("pairs") or []):
        if isinstance(pair.get("p_tukey"), float) and pair["p_tukey"] < alpha:
            significant.append(pair.get("pair"))
    for key in ("pairwise_welch_holm", "pairwise_mann_whitney_holm"):
        for pair in ((posthoc.get(key) or {}).get("pairs") or []):
            adjusted = pair.get("p_holm")
            raw = pair.get("p")
            if raw is None:
                raw = (pair.get("mann_whitney") or {}).get("p")
            value = adjusted if isinstance(adjusted, float) else raw
            if isinstance(value, float) and value < alpha:
                significant.append(pair.get("pair"))
    return significant


def _duplicate_sensitivity(before: pd.DataFrame, after: pd.DataFrame,
                           primary: dict[str, Any] | None) -> dict[str, Any]:
    """Group means with duplicate rows kept vs removed (shows what the de-duplication decision changes)."""
    if not primary or primary.get("design") == "paired":
        return {"status": "not_applicable"}
    outcome, group = primary.get("outcome"), primary.get("group")
    if not outcome or not group or outcome not in before.columns or group not in before.columns:
        return {"status": "unavailable"}

    def summary(frame: pd.DataFrame) -> dict[str, Any]:
        sub = frame[[outcome, group]].dropna(subset=[outcome, group])
        values: dict[str, Any] = {}
        for level, chunk in sub.groupby(group, dropna=True):
            numeric = pd.to_numeric(chunk[outcome], errors="coerce").dropna()
            values[str(level)] = {"n": int(numeric.size),
                                  "mean": float(numeric.mean()) if numeric.size else None}
        return values

    kept, removed = summary(before), summary(after)
    changed = any(kept.get(level, {}).get("n") != removed.get(level, {}).get("n")
                  for level in set(kept) | set(removed))
    return {"status": "ok",
            "rule": "analysis uses the table with exact duplicate rows removed (first kept)",
            "with_duplicates_kept": kept, "with_duplicates_removed": removed,
            "changed_after_deduplication": changed,
            "note": "true when the duplicate decision changes n or a group mean"}


def _qa_checks(result: dict[str, Any], primary: dict[str, Any] | None,
               canonical: dict[str, Any], raw: pd.DataFrame, cleaned: pd.DataFrame,
               alpha: float = 0.05, comparison_attempted: bool = False) -> dict[str, Any]:
    canonical_p = canonical.get("p_raw")
    top_p = result.get("p_value")
    primary_p = result.get("p_value_primary")
    legacy_p = result.get("p_value_legacy")
    headline_mode = result.get("headline_mode")
    canonical_effect = (canonical.get("effect_size") or {}).get("value")
    legacy_result = result.get("legacy_result") or {}
    expected_top_p = {"legacy_compat": legacy_p, "correlation": legacy_p, "primary": canonical_p}.get(headline_mode)
    return {
        "raw_rows": int(len(raw)),
        "clean_rows": int(len(cleaned)),
        "duplicates_removed": (result["cleaning"]["duplicates"] or {}).get("exact_duplicates_removed"),
        "zero_imputation_used": False,
        "missing_values_imputed": False,
        "assumption_checks_present": bool(result["assumptions"].get("normality")),
        "zero_variance_recorded": bool((result["assumptions"] or {}).get("zero_variance")),
        "effect_size_present": bool(result.get("effect_size") is not None),
        "confidence_interval_present": bool(result.get("ci_lower") is not None),
        "primary_result_present": bool(canonical.get("test")),
        "p_value_primary_matches_primary_result": (primary_p == canonical_p) if canonical_p is not None else primary_p is None,
        "p_value_top_matches_headline": (top_p == expected_top_p) if headline_mode else top_p is None,
        "top_level_test_matches_headline": (
            (result.get("test") == result.get("test_legacy")) if headline_mode in {"legacy_compat", "correlation"}
            else ((result.get("test") == result.get("test_primary")) if headline_mode == "primary" else None)
        ),
        "legacy_result_complete": (
            bool(legacy_result) and legacy_result.get("p_raw") == legacy_p
            and all(key in legacy_result for key in ("test", "effect_size", "ci95", "conclusion"))
        ) if legacy_p is not None else None,
        "no_silent_correlation_fallback": (not comparison_attempted)
                                          or canonical.get("p_raw") is not None
                                          or result.get("test") is None,
        "analysis_status": result.get("analysis_status"),
        "contract_status": result.get("contract_status"),
        "primary_track_present": all(key in result for key in ("p_value_primary", "effect_size_primary",
                                                              "test_primary", "effect_name_primary")),
        "legacy_track_present": all(key in result for key in ("p_value_legacy", "effect_size_legacy",
                                                             "test_legacy")),
        "legacy_result_present": result.get("legacy_result") is not None,
        "headline_mode": headline_mode,
        "p_zero_preserved": (
            (canonical_p != 0.0) or (primary_p == 0.0)
        ) and ((legacy_p != 0.0) or (top_p == 0.0)),
        "alpha_used": alpha,
        "multiple_comparison_correction": "Holm (per family + one global family per case)",
        "global_holm_present": (result["inference"].get("global_holm") or {}).get("family_size", 0) > 0,
        "deterministic_design": "seeded bootstrap, stable ordering, Agg figures",
        "primary_conclusion_visible": bool(result.get("conclusion_primary") or result.get("conclusion")),
        "checks": [
            "top-level p/test/effect/CI/conclusion are one complete legacy-compatible headline; "
            "primary_result is the statistically selected primary analysis; legacy_result records the headline source",
            "raw row count equals duplicate removal + kept rows",
            "listwise deletion counts recorded per column",
            "coercion failures recorded with sample values",
            "outlier flags stored, raw values retained",
            "zero variance is recorded instead of silently testing",
        ],
    }


def _write_sqlite_partial(out_dir: str, args: argparse.Namespace, case: dict[str, Any],
                          contract: dict[str, Any], data_path: str, sql: str | None,
                          error: str, log: util.RunLog) -> int:
    """SQLite read/query failure -> honest partial result that still lists the visible tables."""
    required = list(dict.fromkeys(
        list(case.get("contract_fields") or []) + list(contract.get("required_fields", [])) +
        [f.strip() for f in (args.contract_fields or "").split(",") if f.strip()]
    ))
    tables: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(f"file:{data_path}?mode=ro", uri=True)
        try:
            cursor = conn.cursor()
            names = [row[0] for row in cursor.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
            for name in names:
                try:
                    columns = cursor.execute(f'PRAGMA table_info("{name}")').fetchall()
                    count = cursor.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                    tables.append({"table": name, "rows": int(count),
                                   "columns": [{"name": c[1], "type": c[2], "pk": bool(c[5])}
                                               for c in columns]})
                except Exception as exc:  # noqa: BLE001
                    tables.append({"table": name, "error": str(exc)})
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        tables.append({"listing_error": str(exc)})
    limitations = [
        f"SQLite 查询/读取失败：{error}；已列出可见表与列，未做任何统计推断，也未伪造数据。",
        "可用表：" + (", ".join(str(t.get("table", "?")) for t in tables) or "（无）"),
    ]
    result: dict[str, Any] = {
        "case_id": case.get("case_id") or os.path.splitext(os.path.basename(data_path))[0],
        "status": "partial",
        "generated_at_utc": util.utc_now_iso(),
        "reason": f"sqlite query failed: {error}",
        "data": {"source": {"path": data_path, "sha256": util.sha256_file(data_path),
                            "loader": "sqlite", "tables": tables,
                            "queries": [{"sql": sql, "source": "argument"}] if sql else []}},
        "cleaning": {}, "descriptive": {"numeric": {}, "categorical": {}},
        "inference": {"primary": None}, "primary_result": stats_core.primary_result(None),
        "uncertainty": {"reason": "sqlite query failed", "tables_visible": len(tables)},
        "limitations": limitations,
        "human_confirmation": ["检查表名/SQL 与数据库字段语义后重跑（见 data.source.tables）"],
        "sources": {"case_json": args.case_json, "task_md": args.task_md, "data_file": data_path,
                    "sql": sql},
        "change_log": ["run stopped at the SQLite query; table listing kept for diagnosis"],
        "qa": {"status": "not_run"},
        "contract": {"required_fields": required, "missing": required, "present": []},
        "run_manifest": {"command": " ".join(sys.argv), "seed": args.seed,
                         "versions": util.environment_report()},
    }
    result.update({"n": None, "mean": None, "sd": None, "median": None, "p_value": None,
                   "effect_size": None, "ci_lower": None, "ci_upper": None, "test": None,
                   "conclusion": None})
    util.write_json(os.path.join(out_dir, "result.json"), result)
    util.write_text(os.path.join(out_dir, "report.md"),
                    "# SQLite 查询失败（partial）\n\n" + "\n".join(f"- {item}" for item in limitations))
    util.write_text(os.path.join(out_dir, "logs", "run.log"), log.text())
    print(json_dumps({"status": "partial", "reason": str(error), "tables": len(tables),
                      "out_dir": out_dir}))
    return 0


def _write_failure(out_dir: str, args: argparse.Namespace, case: dict[str, Any],
                   contract: dict[str, Any], notes: list[str], reason: str,
                   log: util.RunLog) -> int:
    required = list(dict.fromkeys(list(case.get("contract_fields") or []) +
                                  list(contract.get("required_fields", [])) +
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
        "primary_result": stats_core.primary_result(None),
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
