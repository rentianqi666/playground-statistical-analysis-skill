#!/usr/bin/env python3
"""v5 step 1: inspect the actual case/task/data and write the plan bootstrap."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from lib import case_adapter as ca  # noqa: E402
from lib import plan_schema as ps  # noqa: E402


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    return value


def case_id(case: dict[str, Any], case_path: str | None) -> str:
    for key in ("case_id", "caseId", "caseID", "case_identifier", "id", "case"):
        if isinstance(case.get(key), str) and case[key].strip():
            return case[key].strip()
    if case_path:
        return Path(case_path).stem
    return "unknown-case"


def diagnostics(frame: pd.DataFrame, columns: list[dict[str, Any]]) -> dict[str, Any]:
    """Descriptive / assumption diagnostics for candidate group comparisons.

    These are diagnostics, not primary inferential results. The Agent still
    chooses and predeclares the method in analysis_plan.json.
    """
    out: dict[str, Any] = {"groups": {}, "notes": []}
    numeric = [c["name"] for c in columns if c["inferred_type"] in ("numeric", "mixed")]
    group_cols = [c["name"] for c in columns if c.get("low_cardinality") and c["n_unique"] <= 20]
    try:
        from scipy import stats as st
    except Exception as exc:  # pragma: no cover
        out["notes"].append(f"scipy unavailable in prep: {exc}")
        return out
    for gcol in group_cols:
        if gcol not in frame.columns:
            continue
        for ocol in numeric:
            if ocol == gcol:
                continue
            sub = frame[[gcol, ocol]].dropna()
            if sub.empty:
                continue
            groups = {}
            for level, chunk in sub.groupby(gcol, dropna=True):
                vals = pd.to_numeric(chunk[ocol], errors="coerce").dropna().to_numpy(dtype=float)
                if vals.size:
                    groups[str(level)] = vals
            if len(groups) < 2:
                continue
            ev: dict[str, Any] = {"n_groups": len(groups),
                                  "group_n": {k: int(v.size) for k, v in groups.items()}}
            try:
                sh = {}
                for k, vals in groups.items():
                    if vals.size >= 3 and vals.size <= 5000:
                        w, p = st.shapiro(vals)
                        sh[k] = {"p": float(p), "normal_at_0.05": bool(p > 0.05)}
                    elif vals.size > 5000:
                        stat, p = st.normaltest(vals)
                        sh[k] = {"p": float(p), "normal_at_0.05": bool(p > 0.05), "method": "D'Agostino"}
                    else:
                        sh[k] = {"status": "not_testable_n<3"}
                ev["normality_shapiro"] = sh
            except Exception as exc:
                ev["normality_error"] = str(exc)
            try:
                arrays = [v for v in groups.values() if v.size >= 2]
                if len(arrays) >= 2:
                    stat, p = st.levene(*arrays, center="median")
                    ev["variance_brown_forsythe"] = {"p": float(p), "equal_at_0.05": bool(p > 0.05)}
                else:
                    ev["variance_brown_forsythe"] = {"status": "not_testable"}
            except Exception as exc:
                ev["variance_error"] = str(exc)
            out["groups"].setdefault(gcol, {})[ocol] = ev
    out["notes"].append(
        "These are pre-analysis diagnostics (Shapiro/D'Agostino, Brown-Forsythe), not primary inferential test results; "
        "outcome/group/method must still be predeclared by the Agent in analysis_plan.json."
    )
    return out


def complete_case_plan(shop: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not shop:
        return []
    out = []
    for q in shop.get("questions") or []:
        if not isinstance(q, dict):
            continue
        q = dict(q)
        method = q.get("method")
        if not method:
            continue
        if method not in ps.ALL_METHODS:
            continue
        out.append(q)
    return out


def plan_template(case_id_value: str, context: dict[str, Any], columns: list[dict[str, Any]]) -> dict[str, Any]:
    selected = context.get("selected") or {}
    contract = context.get("contract") or {}
    header_policy = selected.get("header_policy")
    if selected.get("header_policy_inferred") == "ambiguous":
        header_policy = "ambiguous"
    sqlite_selection = selected.get("sqlite_table_selection") or {}
    table_value = (selected.get("loader_meta") or {}).get("table")
    if sqlite_selection.get("status") == "ambiguous":
        table_value = None
    template: dict[str, Any] = {
        "_instructions": ps.PLAN_INSTRUCTIONS,
        "_supported_methods": ps.SUPPORTED_METHODS,
        "_method_rules": ps.METHOD_RULES,
        "_fallback_conditions": ps.FALLBACK_CONDITIONS,
        "schema_version": "5.0",
        "case_id": case_id_value,
        "plan_source": "agent",
        "data": {
            "source_path": selected.get("source_path"),
            "source_sha256": selected.get("source_sha256"),
            "table": table_value,
            "header_policy": header_policy,
        },
        "derive": [],
        "group_order": {},
        "research_questions": [],
        "multiple_comparison": "none",
        "contract_values": {},
        "unresolved_questions": [],
        "_contract": {
            "source": contract.get("source"),
            "raw_type": contract.get("raw_type"),
            "required_fields": contract.get("required_fields") or [],
            "optional_fields": contract.get("optional_fields") or [],
            "field_specs": contract.get("fields") or {},
            "note": ("The scripts fill system/computed fields automatically. Use contract_values only for "
                     "declared narrative/artifact fields that cannot be computed; never supply n/p/statistics/"
                     "effects/CI/status there."),
        },
        "_data_candidates": [
            {k: c.get(k) for k in ("path", "declared", "key_path", "kind", "size")}
            for c in (context.get("candidates") or [])
        ],
        "_header_evidence": selected.get("header_evidence"),
        "_header_policy_inferred": selected.get("header_policy_inferred"),
        "_sqlite_table_selection": sqlite_selection,
    }
    if context.get("case_plan"):
        template["case_plan_seen"] = True
        template["research_questions"] = [
            {k: v for k, v in q.items() if k in (
                "id", "role", "objective", "type", "outcome", "group", "x", "y", "paired_by",
                "method", "fallbacks", "alpha", "multiple_comparison", "effect_size", "ci_level",
                "assumptions", "missing_policy", "duplicate_policy", "posthoc", "plots")}
            for q in context["case_plan"].get("questions", [])
        ]
        template["derive"] = context["case_plan"].get("derive") or []
        template["group_order"] = context["case_plan"].get("group_order") or {}
    template["_example_research_question"] = {
        "id": "RQ1", "role": "primary", "objective": "<the research question from task.md>",
        "type": "group_compare", "outcome": "<numeric outcome column>", "group": "<group column>",
        "method": "welch_t", "fallbacks": [{"condition": "normality_not_met", "method": "mann_whitney_u"}],
        "alpha": 0.05, "multiple_comparison": "none", "effect_size": "Hedges' g", "ci_level": 0.95,
        "assumption_checks": ["normality", "variance"], "missing_policy": "complete_case",
        "duplicate_policy": "preserve_and_report", "posthoc": "none", "plots": ["boxplot"]
    }
    return template


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", default="/input", help="Directory containing case.json/task.md/data.")
    parser.add_argument("--work", default="/app/work", help="Working directory (bootstrap + plan files).")
    parser.add_argument("--case-json", default=None)
    parser.add_argument("--task-md", default=None)
    parser.add_argument("--data", default=None)
    parser.add_argument("--table", default=None)
    parser.add_argument("--header-policy", default="auto", choices=["auto", "header", "no_header"])
    parser.add_argument("--contract-file", default=None)
    args = parser.parse_args(argv)

    os.makedirs(args.work, exist_ok=True)
    try:
        context = ca.build_context(args.input_dir, args.case_json, args.task_md, args.data, args.table,
                                   args.header_policy, args.contract_file)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 2

    case = context.get("case") or {}
    cid = case_id(case, context.get("case_path"))
    selected = context.get("selected") or {}
    bootstrap: dict[str, Any] = {
        "schema_version": "5.0",
        "case_id": cid,
        "input_dir": context.get("input_dir"),
        "case_path": context.get("case_path"),
        "task_path": context.get("task_path"),
        "task_sha256": ca.sha256_file(context["task_path"]) if context.get("task_path") and Path(context["task_path"]).is_file() else None,
        "task_text": context.get("task_text"),
        "selection_reason": context.get("selection_reason"),
        "candidates": [
            {k: v for k, v in c.items() if k in ("path", "declared", "key_path", "kind", "size")}
            for c in context.get("candidates") or []
        ],
        "contract": json_safe(context.get("contract")),
        "dictionary": json_safe(context.get("dictionary")),
        "case_plan": json_safe(context.get("case_plan")),
        "warnings": [],
    }
    if context.get("error"):
        bootstrap["error"] = context["error"]
    if context.get("case_error"):
        bootstrap["warnings"].append(f"case.json parse error: {context['case_error']}")
    if isinstance(selected, dict) and selected.get("frame") is not None:
        frame: pd.DataFrame = selected["frame"]
        cols = ca.infer_column_types(frame)
        bootstrap["data"] = {
            "source_path": selected.get("source_path"),
            "source_sha256": selected.get("source_sha256"),
            "source_kind": selected.get("source_kind"),
            "loader_meta": selected.get("loader_meta"),
            "header_policy": selected.get("header_policy"),
            "header_policy_inferred": selected.get("header_policy_inferred"),
            "header_evidence": selected.get("header_evidence"),
            "column_names_info": selected.get("column_names_info"),
            "columns": cols,
            "aliases": selected.get("aliases"),
            "dataset": selected.get("dataset"),
            "n_rows_raw": int(len(frame)),
            "n_columns": int(frame.shape[1]),
            "n_rows_duplicate_exact": int(frame.duplicated().sum()),
            "duplicate_policy_default": "preserve_and_report",
            "n_missing_cells": int(frame.isna().sum().sum()),
            "sqlite_table_selection": selected.get("sqlite_table_selection"),
            "data_quality_note": "No row is dropped by prepare. Duplicates are reported, not removed.",
        }
        bootstrap["diagnostics"] = diagnostics(frame, cols)
        # work data snapshot (typed as strings downcast only for provenance)
        snap = Path(args.work) / "data_snapshot.csv"
        frame.to_csv(snap, index=False, encoding="utf-8")
        bootstrap["data"]["snapshot_path"] = str(snap)
        bootstrap["column_type_table"] = cols
        if selected.get("header_policy") in ("ambiguous",):
            bootstrap["warnings"].append("Header policy is ambiguous; Agent must resolve header_policy in the plan or review data_snapshot.csv.")
        table_sel = selected.get("sqlite_table_selection") or {}
        if table_sel.get("status") == "ambiguous":
            bootstrap["warnings"].append("SQLite table selection is ambiguous; Agent must set data.table in the plan.")
        if frame.duplicated().sum():
            bootstrap["warnings"].append(
                f"{int(frame.duplicated().sum())} exact duplicate row(s) detected. Default policy preserves them; "
                "do not remove without a task/case rule."
            )
    else:
        bootstrap["data"] = None
        bootstrap["warnings"].append("Data could not be loaded; see selected/error.")

    bootstrap_path = Path(args.work) / "bootstrap.json"
    bootstrap_path.write_text(json.dumps(json_safe(bootstrap), ensure_ascii=False, indent=2), encoding="utf-8")

    template = plan_template(cid, context, bootstrap.get("data", {}).get("columns", []) if bootstrap.get("data") else [])
    template_path = Path(args.work) / "analysis_plan.template.json"
    template_path.write_text(json.dumps(json_safe(template), ensure_ascii=False, indent=2), encoding="utf-8")

    # A case-provided complete plan may be used directly after validation. It is NOT guessed.
    ready_plan = None
    if context.get("case_plan"):
        complete_questions = complete_case_plan(context["case_plan"])
        if complete_questions and len(complete_questions) == len(context["case_plan"].get("questions") or []):
            ready_plan = {
                "schema_version": "5.0", "case_id": cid, "plan_source": "case",
                "data": template["data"], "derive": context["case_plan"].get("derive") or [],
                "group_order": context["case_plan"].get("group_order") or {},
                "research_questions": complete_questions,
                "multiple_comparison": context["case_plan"].get("multiple_comparison") or "none",
                "contract_values": {}, "unresolved_questions": [],
            }
            (Path(args.work) / "analysis_plan.json").write_text(
                json.dumps(json_safe(ready_plan), ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "ok": bool(selected) and not context.get("error"),
        "case_id": cid,
        "data": {
            "source_path": selected.get("source_path") if isinstance(selected, dict) else None,
            "kind": selected.get("source_kind") if isinstance(selected, dict) else None,
            "rows": selected.get("data_rows_count") if isinstance(selected, dict) else None,
            "columns": selected.get("columns") if isinstance(selected, dict) else None,
            "header_policy": selected.get("header_policy") if isinstance(selected, dict) else None,
            "dataset": selected.get("dataset") if isinstance(selected, dict) else None,
            "sqlite_table_selection": selected.get("sqlite_table_selection") if isinstance(selected, dict) else None,
        },
        "bootstrap": str(bootstrap_path),
        "plan_template": str(template_path),
        "ready_case_plan": str(Path(args.work) / "analysis_plan.json") if ready_plan else None,
        "contract_required_fields": (context.get("contract") or {}).get("required_fields") or [],
        "warnings": bootstrap["warnings"],
        "error": context.get("error") or context.get("case_error"),
        "next": "Read bootstrap.json and the original task, then write /app/work/analysis_plan.json "
                "(or edit the case-provided analysis_plan.json if it exists) before running run_case.py.",
    }
    print(json.dumps(json_safe(summary), ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
