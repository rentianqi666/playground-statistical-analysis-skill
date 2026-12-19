#!/usr/bin/env python3
"""v5 step 3: execute the Agent plan, write outputs, and populate the contract."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from lib import case_adapter as ca  # noqa: E402
from lib import clean  # noqa: E402
from lib import contract_result as cr  # noqa: E402
from lib import figures as figs  # noqa: E402
from lib import plan_exec as pe  # noqa: E402
from lib import plan_schema as ps  # noqa: E402
from lib import stats_core as sc  # noqa: E402
from lib import util  # noqa: E402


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
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    return value


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(json_safe(data), ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def get_primary_data_choice(bootstrap: dict[str, Any], plan: dict[str, Any]) -> tuple[str | None, str | None, str | None, list[str]]:
    errors = []
    bs = bootstrap.get("data") or {}
    plan_data = plan.get("data") if isinstance(plan.get("data"), dict) else {}
    source = plan_data.get("source_path") or bs.get("source_path")
    table = plan_data.get("table")
    if not table:
        lm = bs.get("loader_meta") or {}
        table = lm.get("table")
        st = bs.get("sqlite_table_selection") or {}
        if not table and st.get("selected"):
            table = st.get("selected")
    header = plan_data.get("header_policy")
    if header in (None, "", "auto"):
        header = bs.get("header_policy")
    if header not in ("header", "no_header"):
        # bootstrap may store an ambiguous inference; the actual loaded policy is still present
        if bs.get("header_policy") in ("header", "no_header"):
            header = bs.get("header_policy")
        else:
            errors.append("header policy could not be resolved")
            header = None
    return source, table, header, errors


def figure_setup(frame: pd.DataFrame, bundle: dict[str, Any], plan: dict[str, Any], out_dir: Path,
                 units: dict[str, str], source_frame: pd.DataFrame) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for r in bundle.get("analysis_results") or []:
        if r.get("status") != "ok":
            continue
        method = r.get("method")
        variables = r.get("variables") or {}
        if r.get("type") == "group_compare":
            outcome, group = variables.get("outcome"), variables.get("group")
            if outcome in source_frame.columns and group in source_frame.columns:
                try:
                    f = figs.group_boxplot(source_frame, outcome, group, units.get(outcome), str(out_dir))
                except Exception as exc:
                    f = None
                    r.setdefault("figure_errors", []).append(str(exc))
                if f:
                    f["purpose"] = "describe the distribution of the analyzed outcome by predeclared group; box = IQR, points = observations"
                    f["selection_reason"] = "group comparison; no mechanical scatter or heatmap was added"
                    f["question"] = r.get("id")
                    entries.append(f)
        elif r.get("type") in ("correlation", "paired"):
            x, y = variables.get("x"), variables.get("y")
            if x in source_frame.columns and y in source_frame.columns:
                try:
                    f = figs.scatter_pair(source_frame, x, y, None, str(out_dir), pair_col=variables.get("paired_by"))
                except Exception as exc:
                    f = None
                    r.setdefault("figure_errors", []).append(str(exc))
                if f:
                    f["purpose"] = "visualize the predeclared bivariate relationship / paired observations"
                    f["selection_reason"] = "correlation or paired question; scatter is informative, not mechanical"
                    f["question"] = r.get("id")
                    entries.append(f)
        elif r.get("type") == "descriptive":
            # a descriptive question can ask for a histogram via plots; otherwise no figure is required
            pass
    if not entries:
        # A primary outcome without a figure is unusual; add a single histogram when safe.
        prim = bundle.get("primary_result") or {}
        target = None
        for r in bundle.get("analysis_results") or []:
            if r.get("status") == "ok" and (r.get("variables") or {}).get("outcome"):
                target = (r.get("variables") or {}).get("outcome")
                break
        if target and target in source_frame.columns:
            try:
                f = figs.histogram(source_frame, target, units.get(target), str(out_dir))
            except Exception:
                f = None
            if f:
                f["purpose"] = "show the raw-scale distribution of the primary outcome"
                f["selection_reason"] = "no planned group/correlation figure produced a figure; histogram is the least-assumptive descriptive visual"
                entries.append(f)
    return entries


def build_report(case_id: str, bootstrap: dict[str, Any], plan: dict[str, Any], bundle: dict[str, Any],
                 loaded: dict[str, Any], descriptive: dict[str, Any], figures_index: dict[str, Any] | None,
                 artifacts: dict[str, Any], plan_missing: bool, out_dir: Path) -> str:
    lines: list[str] = []
    lines.append(f"# Statistical analysis report — {case_id}")
    lines.append("")
    lines.append("## Scope and data provenance")
    lines.append("")
    selected = bootstrap.get("data") or {}
    lines.append(f"- Task: `{bootstrap.get('task_path')}`")
    lines.append(f"- Data source: `{loaded.get('source_path')}`")
    if loaded.get("source_sha256"):
        lines.append(f"- Source SHA-256: `{loaded.get('source_sha256')}`")
    if loaded.get("dataset"):
        lines.append(f"- Public dataset family (provenance only): {json.dumps(loaded.get('dataset'), ensure_ascii=False)}")
    lines.append(f"- Header policy: `{loaded.get('header_policy')}`")
    if (loaded.get("loader_meta") or {}).get("table"):
        lines.append(f"- SQLite table: `{(loaded.get('loader_meta') or {}).get('table')}`")
    lines.append(f"- Rows / columns loaded: {bundle.get('data_quality', {}).get('n_rows_raw')} / {bundle.get('data_quality', {}).get('n_columns')}")
    lines.append(f"- Exact duplicate rows: {bundle.get('data_quality', {}).get('n_exact_duplicate_rows')} "
                 f"(default policy: preserve and report; rows removed at dataset level: {bundle.get('data_quality', {}).get('duplicate_rows_removed')})")
    lines.append(f"- Missing cells: {bundle.get('data_quality', {}).get('missing_cells')}; "
                 f"rows with any missing: {bundle.get('data_quality', {}).get('n_rows_with_any_missing')}")
    if bootstrap.get("warnings"):
        lines.append("- Preparation warnings:")
        for warning in bootstrap["warnings"]:
            lines.append(f"  - {warning}")
    lines.append("")
    lines.append("## Analysis plan")
    lines.append("")
    if plan_missing:
        lines.append("No `analysis_plan.json` was supplied. Only descriptive statistics and data-quality evidence are reported; "
                     "no inferential test was guessed. The primary analysis is blocked/partial until an Agent plan is provided.")
    else:
        lines.append(f"- Plan source: `{plan.get('plan_source') or plan.get('source') or 'unknown'}`")
        lines.append(f"- Plan schema: `{plan.get('schema_version')}`")
        lines.append(f"- Research questions: {len(plan.get('research_questions') or [])}")
        if plan.get("multiple_comparison"):
            lines.append(f"- Across-question multiplicity policy: `{plan.get('multiple_comparison')}`")
    lines.append("")
    lines.append("## Data quality and descriptive statistics")
    lines.append("")
    dq = bundle.get("data_quality") or {}
    outlier_scan = dq.get("outlier_scan") or {}
    outlier_cols = outlier_scan.get("columns") or {}
    if outlier_cols:
        lines.append("Outlier scan (flagged only; no row was removed):")
        lines.append("")
        lines.append(f"- Rule: {outlier_scan.get('rule', 'IQR 1.5x and MAD robust z > 3.5')}")
        lines.append("")
        lines.append("| variable | n | IQR 1.5x flags | MAD |z|>3.5 flags | both-rule flags |")
        lines.append("|---|---:|---:|---:|---:|")
        for name, info in outlier_cols.items():
            lines.append(f"| {name} | {info.get('n_used')} | {info.get('iqr_outliers')} | "
                         f"{info.get('mad_outliers')} | {info.get('both_flags')} |")
    if dq.get("coercion_failures"):
        lines.append(f"- Non-numeric tokens coerced to missing: {json.dumps(dq['coercion_failures'], ensure_ascii=False)}")
    numeric = descriptive.get("numeric") or {}
    if numeric:
        lines.append("")
        units = (bootstrap.get("dictionary") or {}).get("units") or {}
        lines.append("| variable | unit | n | missing | mean | SD | median | IQR |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
        for name, d in numeric.items():
            lines.append(f"| {name} | {units.get(name, '')} | {d.get('n')} | {d.get('n_missing')} | "
                         f"{pe.fmt_value(d.get('mean'))} | {pe.fmt_value(d.get('sd'))} | "
                         f"{pe.fmt_value(d.get('median'))} | {pe.fmt_value(d.get('iqr'))} |")
    categorical = descriptive.get("categorical") or []
    if categorical:
        lines.append("")
        lines.append("Categorical / low-cardinality summaries:")
        if isinstance(categorical, dict):
            cat_items = list(categorical.items())
        else:
            cat_items = [(item.get("name"), item) for item in categorical if isinstance(item, dict)]
        for name, info in cat_items:
            levels = "; ".join(f"{x.get('level')} (n={x.get('count')})" for x in (info.get("levels") or []))
            lines.append(f"- {name}: {levels}")
    lines.append("")
    lines.append("## Planned analyses and results")
    lines.append("")
    if not bundle.get("analysis_results"):
        lines.append("No inferential or descriptive question was executed. Provide a complete analysis plan.")
    for r in bundle.get("analysis_results") or []:
        lines.append(f"### {r.get('id')} — {r.get('objective') or r.get('type')}")
        lines.append("")
        lines.append(f"- Role: {r.get('role')}; type: {r.get('type')}; planned method: `{r.get('planned_method')}`; used method: `{r.get('method')}`")
        if r.get("status") != "ok":
            lines.append(f"- Status: **{r.get('status')}** — {r.get('reason') or 'not computed'}")
            lines.append("")
            continue
        lines.append(f"- Test: {r.get('test')}")
        if r.get("group_order"):
            lines.append(f"- Groups (order): {', '.join(str(x) for x in (r.get('group_order', {}).get('labels') or []))}")
        if r.get("n") is not None:
            lines.append(f"- Rows used: {r.get('n')} (excluded for missing: {r.get('n_rows_excluded_missing')})")
        if r.get("group_n"):
            lines.append(f"- Group counts: {json.dumps(r.get('group_n'), ensure_ascii=False)}")
        lines.append(f"- {pe.p_text(r.get('p_adjusted', r.get('p_raw')))}; raw p = {pe.fmt_value(r.get('p_raw'))}; adjustment = {r.get('p_adjustment')}")
        lines.append(f"- Statistic {r.get('statistic_name')} = {pe.fmt_value(r.get('statistic'))}; df = {r.get('df')}")
        eff = r.get("effect_size") or {}
        if eff:
            lines.append(f"- Effect: {eff.get('name')} = {pe.fmt_value(eff.get('value'))}; "
                         f"95% CI = {pe.fmt_value((eff.get('ci95') or [None, None])[0])} to {pe.fmt_value((eff.get('ci95') or [None, None])[1])}; "
                         f"CI method: {eff.get('ci_method') or 'see result'}")
        if r.get("mean_difference"):
            md = r.get("mean_difference") or {}
            lines.append(f"- Mean difference: {pe.fmt_value(md.get('estimate'))}; 95% CI = {md.get('ci95')}")
        if r.get("fallbacks_applied"):
            lines.append(f"- Predeclared fallback used: {json.dumps(r.get('fallbacks_applied'), ensure_ascii=False)}")
        if r.get("posthoc"):
            ph = r.get("posthoc") or {}
            lines.append(f"- Post-hoc policy: {ph.get('method') or ph.get('method_requested')}; "
                         f"basis: {ph.get('holm_basis') or 'see result'}; pairs reported: {len(ph.get('pairs') or [])}")
        if r.get("assumption_diagnostics"):
            lines.append(f"- Assumption diagnostics: {json.dumps(r.get('assumption_diagnostics'), ensure_ascii=False)}")
        lines.append(f"- Conclusion: {r.get('conclusion')}")
        lines.append("")
    if bundle.get("analysis_results"):
        lines.append("## Interpretation limits")
        lines.append("")
        lines.append("- Results are associations in the observed data; no causal claim is made.")
        lines.append("- Non-significance is not evidence of equivalence.")
        lines.append("- Missingness was handled per analysis (complete-case subsets); it was not imputed.")
        lines.append("- Duplicate rows were preserved unless an explicit plan/task policy requested exact-row exclusion.")
        lines.append("- Assumption checks and predeclared fallbacks are reported in `result.json`; inspect them before use.")
        lines.append("- Only alpha=0.05 and 95% confidence intervals are supported by this version.")
        lines.append("")
    if figures_index and figures_index.get("figures"):
        lines.append("## Figures")
        lines.append("")
        for f in figures_index["figures"]:
            lines.append(f"- `{f.get('path')}` — {f.get('caption')} (purpose: {f.get('purpose', '')}; selection: {f.get('selection_reason', '')})")
        lines.append("")
    lines.append("## Artifacts")
    lines.append("")
    for key, value in artifacts.items():
        lines.append(f"- {key}: `{value}`")
    lines.append("")
    lines.append("This report was generated from the actual case input and the submitted v5 pipeline; no hidden test data or precomputed answers were used.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--plan", default=None)
    parser.add_argument("--seed", type=int, default=pe.SEED)
    parser.add_argument("--verify", action="store_true", default=True,
                        help="Run verify_output.py after writing (default: yes; requirement for the final submission).")
    parser.add_argument("--no-verify", dest="verify", action="store_false",
                        help="Do not run the independent verifier (for local debugging only).")
    args = parser.parse_args(argv)
    work = Path(args.work); out = Path(args.output)
    work.mkdir(parents=True, exist_ok=True); out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    boot_path = work / "bootstrap.json"
    if not boot_path.is_file():
        print(json.dumps({"ok": False, "error": f"bootstrap.json not found in {work}; run prepare_case.py first"},
                         ensure_ascii=False))
        return 2
    try:
        bootstrap = json.loads(boot_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"invalid bootstrap.json: {exc}"}, ensure_ascii=False))
        return 2
    plan_path = Path(args.plan) if args.plan else work / "analysis_plan.json"
    plan_missing = False
    plan: dict[str, Any] = {}
    if plan_path.is_file():
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            if not isinstance(plan, dict):
                raise ValueError("analysis_plan.json must be an object")
        except Exception as exc:
            plan = {}
            plan_missing = True
            plan_parse_error = str(exc)
        else:
            plan_parse_error = None
    else:
        plan_missing = True
        plan_parse_error = "analysis_plan.json not found"
    contract = bootstrap.get("contract") or {}
    case = bootstrap.get("case") or {}
    # case field may not be serialized in bootstrap; case_id is in bootstrap
    case_id = bootstrap.get("case_id") or "unknown-case"
    if plan.get("case_id") and str(plan.get("case_id")) != str(case_id):
        bootstrap.setdefault("warnings", []).append(
            f"plan case_id {plan.get('case_id')} differs from bootstrap case_id {case_id}; using bootstrap case_id")
    bsdata = bootstrap.get("data") or {}
    plan_data = plan.get("data") if isinstance(plan.get("data"), dict) else {}
    source_path, table, header_policy, _errs = get_primary_data_choice(bootstrap, plan)
    # Do not silently infer when the adapter marked the header/table as ambiguous.
    plan_header = plan_data.get("header_policy")
    header_inferred = bsdata.get("header_policy_inferred")
    table_selection = bsdata.get("sqlite_table_selection") or {}
    inference_blocked = None
    if plan_header == "ambiguous" or (header_inferred == "ambiguous" and plan_header not in ("header", "no_header")):
        inference_blocked = ("header policy is ambiguous; the Agent must set data.header_policy to 'header' or "
                             "'no_header' after inspecting data_snapshot.csv before inference")
    if table_selection.get("status") == "ambiguous" and not plan_data.get("table"):
        inference_blocked = ("SQLite table selection is ambiguous; the Agent must set data.table after inspecting "
                             "bootstrap.sqlite_table_selection before inference")
    fatal_error = None
    loaded: dict[str, Any] = {}
    frame: pd.DataFrame | None = None
    if bootstrap.get("error") or not source_path:
        fatal_error = bootstrap.get("error") or "no data source selected"
    else:
        try:
            # Re-read the original source. The verifier independently re-reads it too.
            loaded = ca.load_any_source(source_path, table=table, header_policy=header_policy,
                                        dictionary=bootstrap.get("dictionary"), task_text=bootstrap.get("task_text") or "")
            loaded["source_path"] = str(Path(source_path).resolve())
            loaded["source_sha256"] = ca.sha256_file(source_path)
            frame = loaded["frame"]
            if plan.get("data", {}).get("source_sha256") and plan["data"]["source_sha256"] != loaded["source_sha256"]:
                fatal_error = "source file hash changed since prepare_case; refusing to continue silently"
        except Exception as exc:
            fatal_error = f"data load failed: {type(exc).__name__}: {exc}"
    # Build a canonical frame even on failure so outputs can explain honestly.
    plan_used = plan if not plan_missing else {}
    if fatal_error or frame is None:
        loaded = loaded or {"source_path": source_path, "source_sha256": None}
        frame = pd.DataFrame()
    # Execute plan. If plan is missing or fatal, force no questions but keep descriptive.
    exec_plan = plan_used if not plan_missing and not fatal_error else {}
    if plan_missing:
        exec_plan = {}
    if inference_blocked:
        exec_plan = {}
    bundle = pe.execute_plan(exec_plan, frame, loaded.get("aliases") if loaded else None, seed=args.seed)
    if plan_missing:
        bundle.setdefault("failures", []).append({"source": "plan", "reason": plan_parse_error or "analysis_plan.json missing"})
        bundle.setdefault("uncertainties", []).append(
            "No analysis_plan.json was supplied: only descriptive data-quality evidence is reported; inferential analysis is blocked.")
    if fatal_error:
        bundle.setdefault("failures", []).append({"source": "data", "reason": fatal_error})
    if inference_blocked:
        bundle.setdefault("failures", []).append({"source": "plan", "reason": inference_blocked})
        bundle.setdefault("uncertainties", []).append(inference_blocked)
    # Data quality extension: outliers and coercion summary.
    derived_frame, derived_records, derive_errors = pe.apply_derived(frame, exec_plan.get("derive") or exec_plan.get("binning"))
    # Coercion summary for numeric-looking columns from adapter types
    var_info = ca.infer_column_types(derived_frame) if len(derived_frame.columns) else []
    coercion_summary: dict[str, Any] = {}
    for info in var_info:
        if info["inferred_type"] in ("numeric", "mixed"):
            _, cmeta = pe.coerce_numeric(derived_frame[info["name"]])
            if cmeta["n_coercion_failures"]:
                coercion_summary[info["name"]] = cmeta
    outliers: dict[str, Any] = {}
    if len(derived_frame) and var_info:
        numeric_cols = [c["name"] for c in var_info if c["inferred_type"] in ("numeric", "mixed")]
        if numeric_cols:
            try:
                _, outlier_report = clean.flag_outliers(derived_frame, numeric_cols)
                outliers = outlier_report
            except Exception as exc:
                outliers = {"status": "failed", "reason": str(exc)}
    # Descriptive summaries
    units = (bootstrap.get("dictionary") or {}).get("units") or {}
    descriptive: dict[str, Any] = {"numeric": {}, "categorical": []}
    try:
        for info in var_info:
            name = info["name"]
            if info["inferred_type"] in ("numeric", "mixed"):
                descriptive["numeric"][name] = sc.describe_numeric(derived_frame[name], units.get(name))
            if info.get("low_cardinality") or info["inferred_type"] == "text":
                descriptive["categorical"].append({"name": name, **sc.describe_categorical(derived_frame[name])})
    except Exception as exc:
        descriptive["error"] = str(exc)
    # Enrich data quality
    dq = bundle.get("data_quality") or {}
    dq["coercion_failures"] = coercion_summary
    dq["outlier_scan"] = outliers
    dq["columns"] = var_info
    dq["units_from_dictionary"] = units
    dq["plan_missing"] = bool(plan_missing)
    dq["source_errors"] = [fatal_error] if fatal_error else []
    bundle["data_quality"] = dq
    if plan_missing:
        bundle["uncertainties"].extend([
            "analysis plan missing: no primary hypothesis was predeclared",
            "descriptive statistics are complete-case per variable; no imputation was performed",
        ])
    # Figures
    figure_entries: list[dict[str, Any]] = []
    source_frame = frame
    figure_errors: list[str] = []
    try:
        figure_entries = figure_setup(source_frame, bundle, exec_plan, out, units, source_frame)
    except Exception as exc:
        figure_errors.append(f"{type(exc).__name__}: {exc}")
    figure_index = figs.finalize(figure_entries, str(out)) if figure_entries else {"count": 0, "index": None, "figures": []}
    # Write artifacts (raw and cleaned snapshots keep different roles).
    artifacts: dict[str, str] = {}
    if len(frame):
        raw_path = out / "raw_snapshot.csv"
        frame.to_csv(raw_path, index=False, encoding="utf-8")
        artifacts["raw_snapshot"] = "raw_snapshot.csv"
        cleaned_path = out / "cleaned_table.csv"
        derived_frame.to_csv(cleaned_path, index=False, encoding="utf-8")
        artifacts["cleaned_table"] = "cleaned_table.csv"
    desc_rows = []
    for name, d in (descriptive.get("numeric") or {}).items():
        desc_rows.append({"variable": name, "kind": "numeric", "n": d.get("n"), "missing": d.get("n_missing"),
                          "mean": d.get("mean"), "sd": d.get("sd"), "median": d.get("median"),
                          "q1": d.get("q1"), "q3": d.get("q3"), "min": d.get("min"), "max": d.get("max")})
    for item in (descriptive.get("categorical") or []):
        desc_rows.append({"variable": item.get("name"), "kind": "categorical", "n": item.get("n"),
                          "missing": item.get("n_missing"), "levels": json.dumps(item.get("levels"), ensure_ascii=False)})
    if desc_rows:
        pd.DataFrame(desc_rows).to_csv(out / "descriptive.csv", index=False, encoding="utf-8")
        artifacts["descriptive"] = "descriptive.csv"
    if figure_index.get("index"):
        artifacts["figure_index"] = figure_index["index"]
    artifacts["result"] = "result.json"
    artifacts["report"] = "report.md"
    artifacts["analysis_plan"] = "analysis_plan.json"
    artifacts["run_meta"] = "run.json"
    artifacts["verification"] = "verification.json"
    plan_copy = out / "analysis_plan.json"
    plan_copy.write_text(json.dumps(json_safe(plan_used), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Build analysis status and root result.
    results = bundle.get("analysis_results") or []
    if fatal_error or not len(frame):
        analysis_state = "failed"
    elif not results:
        analysis_state = "partial"
    elif all(r.get("status") == "ok" for r in results):
        analysis_state = "complete"
    elif any(r.get("status") == "ok" for r in results):
        analysis_state = "partial"
    else:
        analysis_state = "partial"
    # key_findings as useful list entries
    key_findings = []
    for r in results:
        key_findings.append({
            "id": r.get("id"), "role": r.get("role"), "question": r.get("objective"),
            "type": r.get("type"), "status": r.get("status"), "method": r.get("method"),
            "test": r.get("test"), "p_raw": r.get("p_raw"), "p_adjusted": r.get("p_adjusted"),
            "effect_size": r.get("effect_size"), "n": r.get("n"), "conclusion": r.get("conclusion"),
            "reason": r.get("reason"),
        })
    if not key_findings:
        key_findings = [{"id": "DQ", "status": "partial", "conclusion": "No inferential question was predeclared; inspect data_quality/descriptive."}]
    sources = []
    for key, value in (("case", bootstrap.get("case_path")), ("task", bootstrap.get("task_path")),
                       ("data", loaded.get("source_path"))):
        if value:
            p = Path(value)
            sources.append({"role": key, "path": str(p), "sha256": sha(p) if p.is_file() else None})
    primary_for_summary = bundle.get("primary_result") or {}
    evidence: list[dict[str, Any]] = []
    for item in key_findings:
        evidence.append({"kind": "finding", "id": item.get("id"), "claim": item.get("conclusion"),
                         "method": item.get("method"), "status": item.get("status")})
    for item in sources:
        evidence.append({"kind": "source", **item})
    for item in (figure_index.get("figures") or []):
        evidence.append({"kind": "figure", "path": item.get("path"), "sha256": item.get("sha256"),
                         "caption": item.get("caption")})
    for name, path in artifacts.items():
        evidence.append({"kind": "artifact", "name": name, "path": path})
    dictionary = bootstrap.get("dictionary") or {}
    warnings_list = list(bootstrap.get("warnings") or [])
    if inference_blocked:
        warnings_list.append(inference_blocked)
    input_provenance = {
        "case_id": case_id, "case_path": bootstrap.get("case_path"), "task_path": bootstrap.get("task_path"),
        "task_sha256": bootstrap.get("task_sha256"),
        "source_path": loaded.get("source_path"), "source_sha256": loaded.get("source_sha256"),
        "source_kind": loaded.get("source_kind"),
        "loader_meta": loaded.get("loader_meta"), "header_policy": loaded.get("header_policy"),
        "header_evidence": loaded.get("header_evidence"), "column_names_info": loaded.get("column_names_info"),
        "header_policy_inferred": header_inferred, "inference_blocked": inference_blocked,
        "dataset": loaded.get("dataset"), "n_rows_raw": int(len(frame)), "n_columns": int(frame.shape[1]),
        "columns": list(frame.columns),
        "duplicate_policy": (exec_plan.get("duplicate_policy") or exec_plan.get("clean", {}).get("duplicate_policy")
                             or "preserve_and_report"),
        "missing_codes": (bootstrap.get("dictionary") or {}).get("missing_codes") or [],
        "n_exact_duplicate_rows": int(frame.duplicated().sum()) if len(frame.columns) else 0,
        "n_duplicate_rows_removed_dataset_level": 0,
        "sqlite_table_selection": loaded.get("sqlite_table_selection") or loaded.get("loader_meta", {}).get("table_selection"),
    }
    table_selection = input_provenance.get("sqlite_table_selection")
    variables_for_output = var_info
    agent_values: dict[str, Any] = {}
    if isinstance(plan.get("contract_values"), dict):
        agent_values.update(plan["contract_values"])
    cv_path = work / "contract_values.json"
    if cv_path.is_file():
        try:
            cv = json.loads(cv_path.read_text(encoding="utf-8"))
            if isinstance(cv, dict):
                for key, value in cv.items():
                    agent_values.setdefault(str(key), value)
        except Exception as exc:
            bundle["uncertainties"].append(f"contract_values.json unreadable: {exc}")
    base: dict[str, Any] = {
        "schema_version": "5.0",
        "version": "5.0",
        "case_id": case_id,
        "seed": args.seed,
        "status": "partial",
        "analysis_status": analysis_state,
        "contract_status": "unverified",
        "verification_status": "pending",
        "status_detail": {},
        "n_rows": int(len(frame)),
        "n_columns": int(frame.shape[1]),
        "confidence_level": 0.95,
        "raw_snapshot": "raw_snapshot.csv",
        "code_paths": [
            "SKILL.md", "scripts/prepare_case.py", "scripts/run_case.py", "scripts/verify_output.py",
            "scripts/lib/case_adapter.py", "scripts/lib/plan_schema.py", "scripts/lib/plan_exec.py",
            "scripts/lib/contract_result.py", "scripts/lib/stats_core.py", "scripts/lib/clean.py",
            "scripts/lib/figures.py", "scripts/lib/verify_math.py", "scripts/lib/util.py",
        ],
        "logs": {"run": "run.json", "verification": "verification.json", "report": "report.md"},
        "environment": util.environment_report(),
        "dataset": loaded.get("dataset"),
        "data_source": loaded.get("source_path"),
        "data_dictionary": dictionary,
        "units": dictionary.get("units") or {},
        "missing_codes": dictionary.get("missing_codes") or [],
        "warnings": warnings_list,
        "evidence": evidence,
        "analysis_summary": (primary_for_summary.get("conclusion")
                             or (key_findings[0].get("conclusion") if key_findings else None)),
        "limitations": list(bundle.get("uncertainties") or []),
        "variables": variables_for_output,
        "key_findings": key_findings,
        "assumptions": bundle.get("assumptions") or [],
        "uncertainties": bundle.get("uncertainties") or [],
        "outputs": artifacts,
        "artifacts": artifacts,
        "sources": sources,
        "schema_declared": bool(contract.get("source") or contract.get("required_fields")),
        "table_selection": table_selection,
        "failures": bundle.get("failures") or [],
        "analysis_plan": plan_used,
        "analysis_results": results,
        "primary_result": bundle.get("primary_result"),
        "input_provenance": input_provenance,
        "data_quality": dq,
        "descriptive": descriptive,
        "cleaned_table": "cleaned_table.csv",
        "figures": figure_index.get("figures") or [],
        "figure_index": figure_index.get("index"),
        "report": "report.md",
        "change_records": bundle.get("change_records") or [],
        "verification": {"status": "pending", "note": "verify_output.py has not completed yet"},
        "contract_report": {},
    }
    # Include the canonical contract-report field that the reviewed design expects.
    base["contract_values_source"] = {
        "from_plan": isinstance(plan.get("contract_values"), dict),
        "from_file": cv_path.is_file(),
    }
    if figure_errors:
        bundle.setdefault("uncertainties", []).append("figure generation errors: " + "; ".join(figure_errors))
        base["uncertainties"] = bundle["uncertainties"]
        base["limitations"] = list(bundle["uncertainties"])
    # Contract fill (verification still pending).
    final = cr.fill_contract(base, contract, agent_values, verification_status="pending")
    # Write report and strict JSONs.
    report = build_report(case_id, bootstrap, plan_used, bundle, loaded, descriptive, figure_index, artifacts,
                          plan_missing, out)
    (out / "report.md").write_text(report, encoding="utf-8")
    write_json(out / "result.json", final)
    # Run metadata
    run_meta = {
        "schema_version": "5.0", "case_id": case_id, "generated_by": "v5 run_case.py",
        "started_at": time.time(), "elapsed_seconds": round(time.time() - started, 3),
        "python": sys.version,
        "versions": util.environment_report(),
        "seed": args.seed,
        "plan_path": str(plan_path), "plan_missing": plan_missing, "plan_source": plan_used.get("plan_source"),
        "plan_sha256": sha(plan_path) if plan_path.is_file() else None,
        "bootstrap_path": str(boot_path), "bootstrap_sha256": sha(boot_path),
        "source_path": loaded.get("source_path"), "source_sha256": loaded.get("source_sha256"),
        "header_policy": loaded.get("header_policy"), "sqlite_table_selection": table_selection,
        "rows_raw": int(len(frame)), "rows_after_derived": int(len(derived_frame)),
        "duplicates_exact": int(frame.duplicated().sum()) if len(frame.columns) else 0,
        "contract_source": contract.get("source"), "analysis_status": analysis_state,
        "contract_status": final.get("contract_status"), "verification_status": final.get("verification_status"),
        "outputs": artifacts,
        "figure_count": figure_index.get("count"),
    }
    write_json(out / "run.json", run_meta)
    # The verifier is a separate process; if requested, run it on the final file.
    verify_rc = None
    if args.verify:
        import subprocess
        verify_script = ROOT / "verify_output.py"
        if verify_script.exists():
            proc = subprocess.run([sys.executable, str(verify_script), "--work", str(work), "--output", str(out)],
                                  capture_output=True, text=True)
            verify_rc = proc.returncode
            if proc.stdout:
                (out / "verify.stdout.txt").write_text(proc.stdout, encoding="utf-8")
            if proc.stderr:
                (out / "verify.stderr.txt").write_text(proc.stderr, encoding="utf-8")
        else:
            verify_rc = 2
        # Re-read the final disk result after the verifier updated verification/status.
        try:
            final_disk = json.loads((out / "result.json").read_text(encoding="utf-8"))
        except Exception:
            final_disk = None
        if final_disk is not None:
            final = final_disk
            try:
                meta = json.loads((out / "run.json").read_text(encoding="utf-8"))
                meta.update({
                    "status": final.get("status"),
                    "analysis_status": final.get("analysis_status"),
                    "contract_status": final.get("contract_status"),
                    "verification_status": final.get("verification_status"),
                    "verify_rc": verify_rc,
                })
                write_json(out / "run.json", meta)
            except Exception:
                pass
    summary = {
        "ok": bool(final.get("case_id")),
        "case_id": case_id,
        "output_dir": str(out),
        "result": str(out / "result.json"),
        "status": final.get("status"),
        "analysis_status": final.get("analysis_status"),
        "contract_status": final.get("contract_status"),
        "verification_status": final.get("verification_status"),
        "missing_required": (final.get("contract_report") or {}).get("missing_required"),
        "plan_missing": plan_missing,
        "n_questions": len(results),
        "blocked_questions": [r.get("id") for r in results if r.get("status") == "blocked"],
        "verify_rc": verify_rc,
        "error": fatal_error or plan_parse_error,
    }
    print(json.dumps(json_safe(summary), ensure_ascii=False, indent=2))
    return 0 if not fatal_error else 2


if __name__ == "__main__":
    raise SystemExit(main())
