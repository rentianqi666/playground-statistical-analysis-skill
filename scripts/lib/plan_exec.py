#!/usr/bin/env python3
"""v5 plan execution: execute an Agent-authored plan and return an analysis bundle.

Design rules:
* The Agent chooses research questions, variables and methods BEFORE inference.
* The executor never changes the method because of a main-test p-value. Only
  predeclared condition fallbacks (normality/variance/expected counts) may fire.
* Statistics are computed from the actual case data; nothing is precomputed.
* Duplicate rows are preserved and reported unless the plan explicitly says to
  exclude exact duplicates. Missing rows are dropped per analysis and counted.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as st

from . import case_adapter as ca
from . import plan_schema as ps
from . import stats_core as sc

SEED = 20260101
ALPHA = 0.05
CI_LEVEL = 0.95
METHOD_TITLES = {
    "student_t": "Student t-test (equal variances)",
    "welch_t": "Welch t-test",
    "mann_whitney_u": "Mann-Whitney U test",
    "anova_oneway": "one-way ANOVA",
    "welch_anova": "Welch ANOVA",
    "kruskal_wallis": "Kruskal-Wallis test",
    "pearson_r": "Pearson correlation",
    "spearman_rho": "Spearman rank correlation",
    "paired_t": "paired t-test",
    "wilcoxon_signed_rank": "Wilcoxon signed-rank test",
    "chi_square": "Pearson chi-square test",
    "fisher_exact": "Fisher exact test",
    "descriptive_only": "descriptive statistics only",
}
GROUP_METHODS = ps.TWO_GROUP | ps.MULTI_GROUP


def safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def p_text(p: Any) -> str:
    value = safe_float(p)
    if value is None:
        return "p = NA"
    if value < 0.0001:
        return f"p = {value:.3e}"
    return f"p = {value:.4g}"


def fmt_value(value: Any) -> str:
    if value is None:
        return "NA"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.6g}"
    return str(value)


def label_value(value: Any) -> str:
    if isinstance(value, (np.integer, int)):
        return str(int(value))
    if isinstance(value, (np.floating, float)):
        f = float(value)
        if math.isfinite(f) and f.is_integer():
            return str(int(f))
        return format(f, ".12g")
    return str(value).strip()


def resolve_column(name: Any, columns: list[str], aliases: dict[str, str] | None) -> str | None:
    if name is None:
        return None
    name = str(name).strip()
    if name in columns:
        return name
    nk = ca.norm_key(name)
    if aliases and nk in aliases and aliases[nk] in columns:
        return aliases[nk]
    for col in columns:
        if ca.norm_key(col) == nk:
            return col
    return None


def apply_derived(frame: pd.DataFrame, derive: Any) -> tuple[pd.DataFrame, list[dict[str, Any]], list[str]]:
    out = frame.copy()
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    if not derive:
        return out, records, errors
    if isinstance(derive, dict):
        derive = [derive]
    for i, rule in enumerate(derive):
        if not isinstance(rule, dict):
            errors.append(f"derive[{i}] is not an object")
            continue
        new_col = rule.get("new_column") or rule.get("new") or rule.get("name")
        source = rule.get("from") or rule.get("column") or rule.get("source")
        bins = rule.get("bins")
        labels = rule.get("labels")
        if not new_col or not source:
            errors.append(f"derive[{i}] requires new_column and from/column")
            continue
        if source not in out.columns:
            errors.append(f"derive[{i}] source column not found: {source}")
            continue
        if not bins:
            errors.append(f"derive[{i}] requires bins for numeric binning")
            continue
        try:
            values = pd.to_numeric(out[source], errors="coerce")
            labels_use = labels if labels else None
            new = pd.cut(values, bins=bins, labels=labels_use, right=bool(rule.get("right", False)),
                         include_lowest=bool(rule.get("include_lowest", True)))
            out[str(new_col)] = new.astype("string").str.strip()
            out.loc[out[str(new_col)].isin(["<NA>", "nan"]), str(new_col)] = np.nan
            records.append({"new_column": str(new_col), "from": str(source), "bins": bins,
                            "labels": labels_use, "right": bool(rule.get("right", False))})
        except Exception as exc:
            errors.append(f"derive[{i}] failed: {type(exc).__name__}: {exc}")
    return out, records, errors


def coerce_numeric(series: pd.Series) -> tuple[pd.Series, dict[str, Any]]:
    raw = series.copy()
    numeric = pd.to_numeric(raw, errors="coerce")
    nonmissing = raw.notna()
    became_missing = int((nonmissing & numeric.isna()).sum())
    info = {"n_coercion_failures": became_missing,
            "failure_examples": [str(v) for v in raw[nonmissing & numeric.isna()].head(5).tolist()]}
    return numeric, info


def natural_labels(labels: list[str]) -> list[str]:
    def key(label: str):
        try:
            return (0, float(label), label)
        except Exception:
            return (1, 0.0, label)
    return sorted(labels, key=key)


def group_labels_for(values: pd.Series, preferred: Any = None, known: list[str] | None = None) -> tuple[list[str], dict[str, Any]]:
    seen = [label_value(v) for v in sorted(pd.unique(values.dropna()), key=lambda x: (str(type(x)), str(x)))]
    note = {"source": "observed values", "order": None}
    if known:
        pref: list[str] = []
        if isinstance(known, dict):
            for key in ("labels", "levels", "order", "values"):
                if isinstance(known.get(key), list):
                    pref = [label_value(x) for x in known[key]]
                    break
        elif isinstance(known, list):
            pref = [label_value(x) for x in known]
        if pref:
            used = []
            unresolved = []
            available = {label_value(v) for v in pd.unique(values.dropna())}
            for p in pref:
                if p in available and p not in used:
                    used.append(p)
                else:
                    # case-insensitive fallback
                    hit = next((a for a in available if a.lower() == p.lower() or p.lower() in a.lower()), None)
                    if hit and hit not in used:
                        used.append(hit)
                    else:
                        unresolved.append(p)
            if used:
                seen = used + [v for v in natural_labels(list(available)) if v not in used]
                note = {"source": "plan.group_order", "unresolved": unresolved,
                        "provided": pref, "used": seen}
            else:
                note = {"source": "observed values", "provided": pref, "unresolved": pref}
    else:
        seen = natural_labels(seen)
    return seen, note


def _condition_values(method: str, comp: dict[str, Any] | None, alpha: float,
                      normality_rule: str = "clt_n30", paired: bool = False) -> tuple[dict[str, bool], dict[str, Any]]:
    """Compute diagnostics-only condition flags. None of these use the main test p."""
    flags: dict[str, bool] = {}
    info: dict[str, Any] = {}
    if comp is None:
        return flags, info
    if paired:
        norm = comp.get("normality") or {}
        normal = bool(norm.get("normal_at_alpha"))
        n = int(comp.get("n_pairs") or 0)
        if normality_rule == "clt_n30" and n >= 30:
            flags["normality_not_met"] = False
            info["normality_rule"] = "clt_n30: n_pairs>=30 treated as CLT approximation"
        elif normality_rule == "none":
            flags["normality_not_met"] = False
        else:
            flags["normality_not_met"] = not normal
        sd = safe_float(comp.get("diff_sd"))
        flags["zero_variance"] = bool(sd is None or sd <= 0)
        info.update({"normality": norm, "n_pairs": n, "diff_sd": sd,
                     "normality_rule": normality_rule})
        return flags, info
    norm = comp.get("normality") or {}
    var = comp.get("variance") or {}
    groups = comp.get("labels") or []
    n_by = {str(k): int(v.size) for k, v in (comp.get("_arrays") or {}).items()} if comp.get("_arrays") else {}
    # comp does not carry arrays; estimate from per-group normality entries
    n_vals = [int((norm.get("per_group", {}).get(g) or {}).get("n") or 0) for g in groups]
    all_n30 = bool(n_vals) and all(n >= 30 for n in n_vals)
    if normality_rule == "clt_n30" and all_n30:
        flags["normality_not_met"] = False
        info["normality_rule"] = "clt_n30: all groups n>=30 treated as CLT-based approximation"
    elif normality_rule == "none":
        flags["normality_not_met"] = False
        info["normality_rule"] = "none (not gated)"
    else:
        flags["normality_not_met"] = not bool(norm.get("all_groups_normal_at_alpha"))
        info["normality_rule"] = normality_rule
    flags["variance_not_equal"] = not bool(var.get("equal_variance_at_alpha"))
    zeros = (comp.get("zero_variance") or {}).get("groups") or []
    flags["zero_variance"] = bool(zeros)
    info.update({"normality": norm, "variance": var, "group_n": {labels: n for labels, n in zip(groups, n_vals)},
                 "zero_variance_groups": zeros, "all_groups_n30": all_n30})
    return flags, info


def _required_conditions(method: str) -> list[str]:
    if method in {"student_t"}:
        return ["zero_variance", "variance_not_equal", "normality_not_met"]
    if method in {"welch_t"}:
        return ["zero_variance", "normality_not_met"]
    if method in {"anova_oneway"}:
        return ["zero_variance", "variance_not_equal", "normality_not_met"]
    if method in {"welch_anova"}:
        return ["zero_variance", "normality_not_met"]
    if method == "paired_t":
        return ["zero_variance", "normality_not_met"]
    if method == "chi_square":
        return ["expected_counts_below_5"]
    if method == "fisher_exact":
        return ["not_2x2"]
    if method == "tukey_hsd":
        return []
    return []


def normalize_fallbacks(value: Any) -> list[dict[str, Any]]:
    out = []
    if isinstance(value, dict):
        for condition, method in value.items():
            if isinstance(method, dict):
                condition = method.get("condition") or method.get("when") or condition
                method = method.get("method") or method.get("then")
            if condition and method:
                out.append({"condition": str(condition), "method": str(method)})
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                condition = item.get("condition") or item.get("when") or item.get("if")
                method = item.get("method") or item.get("then") or item.get("fallback")
                if condition and method:
                    out.append({"condition": str(condition), "method": str(method)})
    return out


def _valid_for_group_count(method: str, k: int) -> bool:
    if k == 2:
        return method in ps.TWO_GROUP
    if k >= 3:
        return method in ps.MULTI_GROUP
    return False


def _select_method_with_fallbacks(q: dict[str, Any], method: str, k: int,
                                  flags: dict[str, bool], normality_rule: str) -> tuple[str | None, list[dict[str, Any]], str | None]:
    fallbacks = normalize_fallbacks(q.get("fallbacks"))
    current = method
    applied: list[dict[str, Any]] = []
    for _ in range(5):
        if current not in ps.ALL_METHODS:
            return None, applied, f"unsupported method: {current}"
        req = _required_conditions(current)
        triggered = [c for c in req if flags.get(c)]
        if not triggered:
            return current, applied, None
        # Choose the first declared fallback whose condition is triggered.
        selected = None
        for item in fallbacks:
            condition = item["condition"]
            synonyms = {condition.lower().replace(" ", "_")}
            if condition in ("normality",):
                synonyms.add("normality_not_met")
            if condition in ("variance", "heteroscedasticity"):
                synonyms.add("variance_not_equal")
            if condition in ("expected_counts", "low_expected_counts"):
                synonyms.add("expected_counts_below_5")
            # Compare the triggered condition names against the declared
            # condition and its synonyms. Do NOT compare the declaration with
            # itself here: doing so makes the first fallback match any trigger.
            if any(t.lower().replace(" ", "_") in synonyms for t in triggered):
                selected = item
                break
        if selected is None:
            return None, applied, f"assumption condition(s) {triggered} not met and no declared fallback"
        target = selected["method"]
        if target == current:
            return None, applied, f"fallback loops to the same method: {target}"
        if current in GROUP_METHODS:
            if target not in ps.ALL_METHODS or target not in GROUP_METHODS or not _valid_for_group_count(target, k):
                return None, applied, f"fallback method {target} is invalid for {k} groups"
        applied.append({"from": current, "to": target, "condition": selected["condition"]})
        current = target
    return None, applied, "fallback chain exceeded 5 steps"


def _bootstrap_paired_stat(x: np.ndarray, y: np.ndarray, fn, seed: int, n_boot: int = 2000) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    n = x.size
    index = np.arange(n)
    values = []
    for _ in range(n_boot):
        idx = rng.choice(index, size=n, replace=True)
        try:
            value = fn(x[idx], y[idx])
        except Exception:
            continue
        if value is not None and math.isfinite(float(value)):
            values.append(float(value))
    if len(values) < max(50, n_boot // 20):
        return {"status": "not_computable", "reason": "too few bootstrap replicates",
                "n_boot": len(values), "seed": seed}
    low, high = np.percentile(values, [2.5, 97.5])
    return {"ci95": [float(low), float(high)], "n_boot": len(values), "seed": seed,
            "method": "paired percentile bootstrap"}


def _bootstrap_categorical_v(table: np.ndarray, seed: int, n_boot: int = 2000) -> dict[str, Any]:
    table = np.asarray(table, dtype=float)
    n = float(table.sum())
    if n <= 0 or min(table.shape) < 2:
        return {"status": "not_computable", "reason": "no 2x2 or larger table"}
    probs = table.flatten() / n
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n_boot):
        counts = rng.multinomial(int(n), probs).reshape(table.shape)
        try:
            chi2 = float(st.chi2_contingency(counts, correction=False)[0])
            v = math.sqrt(chi2 / (n * (min(counts.shape) - 1)))
            if math.isfinite(v):
                values.append(v)
        except Exception:
            continue
    if len(values) < max(50, n_boot // 20):
        return {"status": "not_computable", "reason": "too few bootstrap replicates"}
    low, high = np.percentile(values, [2.5, 97.5])
    return {"ci95": [float(low), float(high)], "n_boot": len(values), "seed": seed,
            "method": "multinomial bootstrap"}


def _spearman_ci(x: np.ndarray, y: np.ndarray, seed: int) -> dict[str, Any]:
    def fn(a: np.ndarray, b: np.ndarray) -> float | None:
        if a.size < 4:
            return None
        try:
            return float(st.spearmanr(a, b).statistic)
        except Exception:
            return None
    return _bootstrap_paired_stat(x, y, fn, seed=seed)


def _fisher_or_ci(table: np.ndarray) -> tuple[float | None, list[float] | None, str | None]:
    a, b, c, d = [float(v) for v in table.flatten()]
    odds = (a * d / (b * c)) if (b * c) != 0 else None
    if a > 0 and b > 0 and c > 0 and d > 0:
        se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        low = math.exp(math.log(odds) - 1.96 * se)
        high = math.exp(math.log(odds) + 1.96 * se)
        return odds, [low, high], "Woolf log-odds approximate 95% CI"
    return odds, None, "OR CI unavailable: a zero cell makes the Woolf approximation undefined"


def _posthoc(arrays: dict[str, np.ndarray], method: str, policy: Any) -> dict[str, Any] | None:
    policy = (str(policy).lower() if policy is not None else "holm")
    if policy in ("none", "null", "false", ""):
        return None
    if policy in ("tukey", "tukey_hsd") and method == "anova_oneway":
        try:
            return {"method": "Tukey HSD", **sc.tukey_hsd(arrays)}
        except Exception as exc:
            return {"method": "Tukey HSD", "status": "failed", "reason": str(exc)}
    use_mw = method == "kruskal_wallis"
    variance_equal = method == "anova_oneway" and policy not in ("welch_holm", "welch")
    try:
        out = sc._adjusted_pairwise(arrays, variance_equal=variance_equal, use_mann_whitney=use_mw)
        out["method_requested"] = policy
        out["family"] = METHOD_TITLES.get(method, method)
        return out
    except Exception as exc:
        return {"method": "pairwise Holm", "status": "failed", "reason": str(exc)}


def _effect_from_method(method: str, comp: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    extra: dict[str, Any] = {}
    if method in {"student_t", "welch_t"}:
        return comp.get("effect_size") or {}, extra
    if method == "mann_whitney_u":
        return comp.get("rank_biserial") or {}, extra
    if method in {"anova_oneway", "welch_anova"}:
        return {"name": "eta squared", "value": comp.get("eta_squared"),
                "ci95": comp.get("eta_squared_ci95"),
                "ci_method": comp.get("eta_squared_ci_method"),
                "note": ("eta squared is descriptive for Welch ANOVA; it is not the equal-variance ANOVA effect"
                         if method == "welch_anova" else None)}, extra
    if method == "kruskal_wallis":
        return {"name": "epsilon squared", "value": comp.get("epsilon_squared"),
                "ci95": comp.get("epsilon_squared_ci95"),
                "note": "Kruskal-Wallis rank-based effect size"}, extra
    if method == "paired_t":
        return comp.get("effect_size_dz") or {}, extra
    if method == "wilcoxon_signed_rank":
        return comp.get("rank_biserial") or {}, extra
    return {}, extra


def _effect_value(effect: dict[str, Any] | None) -> Any:
    return (effect or {}).get("value")


def _p_adj_fields(raw: float | None, adjusted: float | None, method: str | None) -> dict[str, Any]:
    return {"p_raw": raw, "p_adjusted": adjusted if adjusted is not None else raw,
            "p_adjustment": method if adjusted is not None and method else "none"}


def _question_base(q: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": q.get("id") or "Q",
        "role": q.get("role") or "secondary",
        "objective": q.get("objective"),
        "type": q.get("type"),
        "method": None,
        "planned_method": q.get("method"),
        "status": "blocked",
        "reason": None,
        "variables": {
            "outcome": q.get("outcome"), "group": q.get("group"), "x": q.get("x"),
            "y": q.get("y"), "paired_by": q.get("paired_by"),
        },
    }


def _block(q: dict[str, Any], reason: str, result: dict[str, Any]) -> dict[str, Any]:
    result["status"] = "blocked"
    result["reason"] = reason
    result["method"] = q.get("method")
    return result


def _pairwise_outcome_stub(q: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    return result


def execute_plan(plan: dict[str, Any], frame: pd.DataFrame, aliases: dict[str, str] | None,
                 seed: int = SEED) -> dict[str, Any]:
    """Execute the plan. The caller handles data loading and output files."""
    frame = frame.copy()
    aliases = aliases or {str(c): c for c in frame.columns}
    # Top-level derive (binning), which is an explicit plan operation.
    frame, derived_records, derive_errors = apply_derived(frame, plan.get("derive") or plan.get("binning"))
    for rec in derived_records:
        aliases[ca.norm_key(rec["new_column"])] = rec["new_column"]
    changes: list[dict[str, Any]] = []
    for rec in derived_records:
        changes.append({"type": "derived_column", **rec})
    failures: list[dict[str, Any]] = []
    uncertainties: list[str] = []
    for err in derive_errors:
        failures.append({"source": "derive", "reason": err})
        uncertainties.append(f"derive error: {err}")
    raw_rows = int(len(frame))
    exact_duplicates = int(frame.duplicated().sum())
    top_policy = (plan.get("duplicate_policy") or plan.get("clean", {}).get("duplicate_policy")
                  or "preserve_and_report")
    top_missing_policy = (plan.get("missing_policy") or plan.get("clean", {}).get("missing_policy")
                          or "complete_case")
    q_raw = plan.get("research_questions")
    if q_raw is None:
        q_raw = plan.get("questions") or plan.get("analyses") or []
    if isinstance(q_raw, dict):
        q_raw = [q_raw]
    questions = q_raw if isinstance(q_raw, list) else []
    group_order_plan = plan.get("group_order") or {}

    # data quality / descriptive summary for the whole case (no inference)
    type_cols = ca.infer_column_types(frame)
    data_quality = {
        "n_rows_raw": raw_rows,
        "n_columns": int(frame.shape[1]),
        "n_exact_duplicate_rows": exact_duplicates,
        "duplicate_policy_default": top_policy,
        "duplicate_rows_removed": 0,
        "duplicate_policy_note": "exact duplicate rows are preserved and reported unless an explicit task/case rule asks to remove them",
        "missing_cells": int(frame.isna().sum().sum()),
        "n_rows_with_any_missing": int(frame.isna().any(axis=1).sum()) if raw_rows else 0,
        "columns": type_cols,
        "derived_columns": derived_records,
    }
    assumptions_root: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for q in questions:
        if not isinstance(q, dict):
            failures.append({"source": "plan", "reason": "research_question is not an object"})
            continue
        base = _question_base(q)
        qid = base["id"]
        qtype = str(q.get("type") or "").strip()
        method = str(q.get("method") or "").strip()
        if not qtype:
            results.append(_block(q, "missing type", base)); continue
        if qtype not in ("group_compare", "correlation", "paired", "categorical_association", "descriptive"):
            results.append(_block(q, f"unsupported research question type: {qtype}", base)); continue
        if not method:
            results.append(_block(q, "missing method; Agent must predeclare the method", base)); continue
        if method not in ps.ALL_METHODS:
            results.append(_block(q, f"unsupported method: {method}", base)); continue
        try:
            alpha = float(q.get("alpha") if q.get("alpha") is not None else ALPHA)
        except Exception:
            alpha = ALPHA
        try:
            ci_level = float(q.get("ci_level") if q.get("ci_level") is not None else CI_LEVEL)
        except Exception:
            ci_level = CI_LEVEL
        if abs(alpha - 0.05) > 1e-12 or abs(ci_level - 0.95) > 1e-12:
            results.append(_block(q, f"v5 currently supports alpha=0.05 and 95% CIs only (got alpha={alpha}, ci_level={ci_level})", base))
            continue
        base["alpha"] = alpha
        base["ci_level"] = ci_level
        base["type"] = qtype
        # duplicate policy for this question; default is preserve
        dup_policy = q.get("duplicate_policy") or top_policy
        missing_policy = q.get("missing_policy") or top_missing_policy
        if dup_policy not in ("preserve_and_report", "exclude_exact_rows"):
            uncertainties.append(f"{qid}: unknown duplicate_policy {dup_policy}; treated as preserve_and_report")
            dup_policy = "preserve_and_report"
        if missing_policy not in ("complete_case", "listwise", "pairwise", "none"):
            uncertainties.append(f"{qid}: unknown missing_policy {missing_policy}; treated as complete_case")
            missing_policy = "complete_case"
        base["duplicate_policy"] = dup_policy
        base["missing_policy"] = missing_policy
        if dup_policy == "exclude_exact_rows" and top_policy != "exclude_exact_rows":
            changes.append({"type": "duplicate_policy_override", "question": qid,
                            "policy": "exclude_exact_rows"})
        # Resolve and validate method family and columns.
        if qtype == "descriptive":
            if method != "descriptive_only":
                results.append(_block(q, "descriptive question must use method descriptive_only", base))
                continue
            base.update({"method": method, "status": "ok", "test": METHOD_TITLES[method],
                         "conclusion": "descriptive-only question; no inferential test was requested"})
            results.append(base)
            continue
        if qtype == "group_compare":
            if method not in GROUP_METHODS:
                results.append(_block(q, f"method {method} is not a group-comparison method", base)); continue
            outcome = resolve_column(q.get("outcome"), list(frame.columns), aliases)
            group = resolve_column(q.get("group"), list(frame.columns), aliases)
            if not outcome or not group:
                results.append(_block(q, "outcome/group column could not be resolved", base)); continue
            base["variables"] = {"outcome": outcome, "group": group, "x": None, "y": None, "paired_by": None}
            # duplicate handling for this question
            qframe = frame
            if dup_policy == "exclude_exact_rows":
                before = len(qframe)
                qframe = qframe.drop_duplicates().reset_index(drop=True)
                base["duplicates_removed"] = before - len(qframe)
            else:
                base["duplicates_removed"] = 0
            mask = qframe[[outcome, group]].notna().all(axis=1)
            used = qframe.loc[mask].copy()
            base["n_rows_used"] = int(len(used))
            base["n_rows_excluded_missing"] = int(len(qframe) - len(used))
            base["n"] = int(len(used))
            # numeric outcome
            y, ymeta = coerce_numeric(used[outcome])
            used = used.assign(__v5_y=y)
            used = used[used["__v5_y"].notna()]
            base["n_rows_used"] = int(len(used))
            base["n_rows_excluded_missing"] = int(len(qframe) - len(used))
            base["n"] = int(len(used))
            if ymeta["n_coercion_failures"]:
                base["coercion_failures_outcome"] = ymeta
            if used.empty:
                results.append(_block(q, "no non-missing numeric observations for outcome", base)); continue
            group_vals = [label_value(v) for v in used[group]]
            used = used.assign(__v5_group=group_vals)
            labels_raw = natural_labels(list(pd.unique(used["__v5_group"])))
            # Use plan group_order if supplied (key can be original/canonical column name)
            known = None
            for key, value in group_order_plan.items():
                if resolve_column(key, list(frame.columns), aliases) == group:
                    known = value
                    break
            labels, order_note = group_labels_for(used["__v5_group"], preferred=known)
            base["group_order"] = {"labels": labels, **order_note}
            arrays = {}
            for label in labels:
                vals = used.loc[used["__v5_group"] == label, "__v5_y"].to_numpy(dtype=float)
                if vals.size:
                    arrays[label] = vals
            k = len(arrays)
            if k < 2:
                results.append(_block(q, "fewer than two groups with data", base)); continue
            if not _valid_for_group_count(method, k):
                results.append(_block(q, f"method {method} is not valid for {k} groups", base)); continue
            base["group_n"] = {label: int(vals.size) for label, vals in arrays.items()}
            comp = sc.compare_groups(arrays, labels, seed=seed)
            normality_rule = q.get("normality_rule") or plan.get("normality_rule") or "clt_n30"
            if normality_rule not in ("clt_n30", "strict", "none"):
                uncertainties.append(f"{qid}: unknown normality_rule {normality_rule}; using clt_n30")
                normality_rule = "clt_n30"
            flags, diag = _condition_values(method, comp, alpha, normality_rule=normality_rule, paired=False)
            base["assumption_diagnostics"] = diag
            base["planned_method"] = method
            used_method, applied, reason = _select_method_with_fallbacks(q, method, k, flags, normality_rule)
            base["fallbacks_applied"] = applied
            if reason:
                base.update({"assumptions": diag, "method": None, "status": "blocked", "reason": reason,
                             "test": METHOD_TITLES.get(method, method)})
                results.append(base); continue
            if used_method is None:
                results.append(_block(q, "could not select a valid method", base)); continue
            base["method"] = used_method
            base["test"] = METHOD_TITLES.get(used_method, used_method)
            # build canonical statistics for selected method
            stat_name = None; statistic = None; df = None; p_raw = None
            if used_method == "student_t":
                node = comp.get("ttest_student") or {}
                stat_name, statistic, df, p_raw = "t", node.get("t"), node.get("df"), node.get("p")
                n1, n2 = arrays[labels[0]], arrays[labels[1]]
                m1, m2 = float(np.mean(n1)), float(np.mean(n2))
                s1, s2 = float(np.std(n1, ddof=1)), float(np.std(n2, ddof=1))
                pooled = math.sqrt(((len(n1) - 1) * s1 ** 2 + (len(n2) - 1) * s2 ** 2) / (len(n1) + len(n2) - 2))
                se = pooled * math.sqrt(1 / len(n1) + 1 / len(n2))
                dfc = len(n1) + len(n2) - 2
                tcrit = float(st.t.ppf(0.975, dfc))
                base["mean_difference"] = {"estimate": m1 - m2, "ci95": [m1 - m2 - tcrit * se, m1 - m2 + tcrit * se],
                                            "se": se, "df": dfc, "method": "pooled Student t"}
                base["effect_size"] = comp.get("effect_size") or {}
            elif used_method == "welch_t":
                node = comp.get("ttest_welch") or {}
                stat_name, statistic, df, p_raw = "t", node.get("t"), node.get("df"), node.get("p")
                base["mean_difference"] = comp.get("mean_difference")
                base["effect_size"] = comp.get("effect_size") or {}
            elif used_method == "mann_whitney_u":
                node = comp.get("mann_whitney") or {}
                stat_name, statistic, df, p_raw = "U", node.get("U"), None, node.get("p")
                base["effect_size"] = comp.get("rank_biserial") or {}
            elif used_method == "anova_oneway":
                node = comp.get("anova") or {}
                stat_name, statistic, df, p_raw = "F", node.get("F"), [node.get("df1"), node.get("df2")], node.get("p")
                base["effect_size"] = _effect_from_method(used_method, comp)[0]
            elif used_method == "welch_anova":
                node = comp.get("welch_anova") or {}
                stat_name, statistic, df, p_raw = "F", node.get("F"), [node.get("df1"), node.get("df2")], node.get("p")
                base["effect_size"] = _effect_from_method(used_method, comp)[0]
            elif used_method == "kruskal_wallis":
                node = comp.get("kruskal_wallis") or {}
                stat_name, statistic, df, p_raw = "H", node.get("H"), node.get("df"), node.get("p")
                base["effect_size"] = _effect_from_method(used_method, comp)[0]
            else:
                results.append(_block(q, f"method {used_method} not implemented for group comparison", base))
                continue
            base["statistic_name"] = stat_name
            base["statistic"] = statistic
            base["df"] = df
            base["p_raw"] = p_raw
            base["alpha"] = alpha
            base["assumptions"] = {"normality": comp.get("normality"), "variance": comp.get("variance"),
                                   "normality_rule": normality_rule, "flags": flags,
                                   "zero_variance": comp.get("zero_variance")}
            if used_method in ps.MULTI_GROUP:
                policy = q.get("posthoc")
                if policy is None:
                    policy = q.get("multiple_comparison") or "holm"
                base["posthoc"] = _posthoc(arrays, used_method, policy)
                base["posthoc_policy"] = policy
            if applied:
                changes.append({"type": "planned_fallback", "question": qid, "steps": applied})
            # short conclusion; adjusted p is filled after all questions are computed
            base["_p_for_conclusion"] = p_raw
            base["_effect_value_for_conclusion"] = _effect_value(base.get("effect_size"))
            base["status"] = "ok" if p_raw is not None else "blocked"
            if p_raw is None:
                base["reason"] = "test did not produce a p-value"
            results.append(base)
            assumptions_root.append({"question": qid, "id": qid, "type": qtype,
                                     "test": base["test"], "assumptions": base.get("assumptions")})
            continue
        # ---------------- correlation ----------------
        if qtype == "correlation":
            if method not in ps.CORRELATION_METHODS:
                results.append(_block(q, f"method {method} is not a correlation method", base)); continue
            xcol = resolve_column(q.get("x"), list(frame.columns), aliases)
            ycol = resolve_column(q.get("y"), list(frame.columns), aliases)
            if not xcol or not ycol:
                results.append(_block(q, "x/y column could not be resolved", base)); continue
            base["variables"] = {"outcome": None, "group": None, "x": xcol, "y": ycol, "paired_by": None}
            qframe = frame
            if dup_policy == "exclude_exact_rows":
                before = len(qframe); qframe = qframe.drop_duplicates().reset_index(drop=True)
                base["duplicates_removed"] = before - len(qframe)
            else:
                base["duplicates_removed"] = 0
            xnum, xmeta = coerce_numeric(qframe[xcol])
            ynum, ymeta = coerce_numeric(qframe[ycol])
            used = pd.DataFrame({"x": xnum, "y": ynum}).dropna()
            base["n"] = int(len(used))
            base["n_rows_used"] = int(len(used))
            base["n_rows_excluded_missing"] = int(len(qframe) - len(used))
            if xmeta["n_coercion_failures"] or ymeta["n_coercion_failures"]:
                base["coercion_failures"] = {"x": xmeta, "y": ymeta}
            xarr = used["x"].to_numpy(dtype=float); yarr = used["y"].to_numpy(dtype=float)
            comp = sc.correlation(used["x"], used["y"], seed=seed)
            base["planned_method"] = method
            base["method"] = method
            npairs = int(len(used))
            if npairs < 4:
                results.append(_block(q, "fewer than 4 complete pairs", base)); continue
            if method == "pearson_r":
                p_raw = comp.get("pearson_p"); value = comp.get("pearson_r"); ci = comp.get("pearson_ci95")
                base["test"] = METHOD_TITLES[method]
                base["statistic_name"] = "r"; base["statistic"] = value; base["df"] = npairs - 2
                base["effect_size"] = {"name": "Pearson r", "value": value, "ci95": ci,
                                        "ci_method": "Fisher z (95%)"}
                base["p_raw"] = p_raw
                base["assumptions"] = {"normality": None, "rules": "Pearson linearity/outlier sensitivity is visual; no formal gate; see scatter"}
            else:
                p_raw = comp.get("spearman_p"); value = comp.get("spearman_rho")
                ci = _spearman_ci(xarr, yarr, seed)
                base["test"] = METHOD_TITLES[method]
                base["statistic_name"] = "rho"; base["statistic"] = value; base["df"] = npairs - 2
                base["effect_size"] = {"name": "Spearman rho", "value": value, "ci95": ci.get("ci95"),
                                        "ci_method": ci.get("method"), "ci_status": ci.get("status")}
                base["p_raw"] = p_raw
                base["assumptions"] = {"rules": "Spearman assumes monotonic association; no normality gate"}
            base["alpha"] = alpha
            base["_p_for_conclusion"] = p_raw
            base["_effect_value_for_conclusion"] = value
            base["status"] = "ok" if p_raw is not None else "blocked"
            if p_raw is None:
                base["reason"] = "correlation did not produce a p-value"
            results.append(base)
            assumptions_root.append({"question": qid, "id": qid, "type": qtype, "test": base["test"],
                                     "assumptions": base.get("assumptions")})
            continue
        # ---------------- paired ----------------
        if qtype == "paired":
            if method not in ps.PAIRED_METHODS:
                results.append(_block(q, f"method {method} is not a paired method", base)); continue
            xcol = resolve_column(q.get("x"), list(frame.columns), aliases)
            ycol = resolve_column(q.get("y"), list(frame.columns), aliases)
            if not xcol or not ycol:
                results.append(_block(q, "x/y paired columns could not be resolved", base)); continue
            base["variables"] = {"outcome": None, "group": None, "x": xcol, "y": ycol, "paired_by": q.get("paired_by")}
            if q.get("paired_by"):
                uncertainties.append(f"{qid}: paired_by={q.get('paired_by')} supplied; v5 pairs x/y row-wise. Wide-format pairing is used.")
            qframe = frame
            if dup_policy == "exclude_exact_rows":
                before = len(qframe); qframe = qframe.drop_duplicates().reset_index(drop=True)
                base["duplicates_removed"] = before - len(qframe)
            else:
                base["duplicates_removed"] = 0
            xnum, xmeta = coerce_numeric(qframe[xcol])
            ynum, ymeta = coerce_numeric(qframe[ycol])
            used = pd.DataFrame({"x": xnum, "y": ynum}).dropna()
            xarr = used["x"].to_numpy(dtype=float); yarr = used["y"].to_numpy(dtype=float)
            base["n_pairs"] = int(len(used)); base["n"] = int(len(used))
            base["n_rows_used"] = int(len(used)); base["n_rows_excluded_missing"] = int(len(qframe) - len(used))
            if xmeta["n_coercion_failures"] or ymeta["n_coercion_failures"]:
                base["coercion_failures"] = {"x": xmeta, "y": ymeta}
            comp = sc.paired_test(xarr, yarr, seed=seed, alpha=alpha)
            if comp.get("status") == "not_computable":
                results.append(_block(q, comp.get("reason") or "paired test not computable", base)); continue
            normality_rule = q.get("normality_rule") or plan.get("normality_rule") or "clt_n30"
            flags, diag = _condition_values(method, comp, alpha, normality_rule=normality_rule, paired=True)
            base["assumption_diagnostics"] = diag
            base["planned_method"] = method
            used_method, applied, reason = _select_method_with_fallbacks(q, method, 2, flags, normality_rule)
            base["fallbacks_applied"] = applied
            if reason:
                base.update({"assumptions": diag, "method": None, "status": "blocked", "reason": reason,
                             "test": METHOD_TITLES.get(method, method)})
                results.append(base); continue
            if used_method not in ps.PAIRED_METHODS:
                base.update({"assumptions": diag, "method": None, "status": "blocked",
                             "reason": f"fallback method {used_method} is not a paired method",
                             "test": METHOD_TITLES.get(method, method)})
                results.append(base); continue
            base["method"] = used_method; base["test"] = METHOD_TITLES.get(used_method, used_method)
            if used_method == "paired_t":
                node = comp.get("paired_t") or {}
                base["statistic_name"] = "t"; base["statistic"] = node.get("t"); base["p_raw"] = node.get("p")
                base["df"] = node.get("df"); base["effect_size"] = comp.get("effect_size_dz") or {}
                base["mean_difference"] = comp.get("mean_difference")
            else:
                node = comp.get("wilcoxon") or {}
                base["statistic_name"] = "W"; base["statistic"] = node.get("statistic"); base["p_raw"] = node.get("p")
                base["df"] = None; base["effect_size"] = comp.get("rank_biserial") or {}
                base["median_difference"] = comp.get("median_difference")
            base["assumptions"] = {"normality": comp.get("normality"), "normality_rule": normality_rule,
                                   "flags": flags}
            if applied:
                changes.append({"type": "planned_fallback", "question": qid, "steps": applied})
            base["alpha"] = alpha
            base["_p_for_conclusion"] = base.get("p_raw")
            base["_effect_value_for_conclusion"] = _effect_value(base.get("effect_size"))
            base["status"] = "ok" if base.get("p_raw") is not None else "blocked"
            if base.get("p_raw") is None:
                base["reason"] = "paired test did not produce a p-value"
            results.append(base)
            assumptions_root.append({"question": qid, "id": qid, "type": qtype, "test": base["test"],
                                     "assumptions": base.get("assumptions")})
            continue
        # ---------------- categorical association ----------------
        if qtype == "categorical_association":
            if method not in ps.CATEGORICAL_METHODS:
                results.append(_block(q, f"method {method} is not a categorical-association method", base)); continue
            xcol = resolve_column(q.get("x") or q.get("outcome"), list(frame.columns), aliases)
            ycol = resolve_column(q.get("y") or q.get("group"), list(frame.columns), aliases)
            if not xcol or not ycol:
                results.append(_block(q, "x/y categorical columns could not be resolved", base)); continue
            base["variables"] = {"outcome": None, "group": None, "x": xcol, "y": ycol, "paired_by": None}
            qframe = frame
            if dup_policy == "exclude_exact_rows":
                before = len(qframe); qframe = qframe.drop_duplicates().reset_index(drop=True)
                base["duplicates_removed"] = before - len(qframe)
            else:
                base["duplicates_removed"] = 0
            used = qframe[[xcol, ycol]].dropna().astype(str)
            base["n"] = int(len(used)); base["n_rows_used"] = int(len(used))
            base["n_rows_excluded_missing"] = int(len(qframe) - len(used))
            if len(used) < 2:
                results.append(_block(q, "fewer than 2 complete observations", base)); continue
            levels_x = natural_labels(list(pd.unique(used[xcol])))
            levels_y = natural_labels(list(pd.unique(used[ycol])))
            table = pd.crosstab(used[ycol], used[xcol]).reindex(index=levels_y, columns=levels_x, fill_value=0).to_numpy()
            if table.shape != (2, 2) and method == "fisher_exact":
                results.append(_block(q, "Fisher exact in v5 supports only 2x2 tables", base)); continue
            try:
                chi2, p_chi, dof, expected = st.chi2_contingency(table, correction=False)
                comp_chi = {"chi2": float(chi2), "p": float(p_chi), "df": int(dof),
                            "expected_min": float(expected.min()), "n": int(table.sum())}
            except Exception as exc:
                results.append(_block(q, f"contingency table failed: {exc}", base)); continue
            flags = {"expected_counts_below_5": bool(comp_chi["expected_min"] < 5),
                     "not_2x2": bool(table.shape != (2, 2))}
            base["assumption_diagnostics"] = {"expected_min": comp_chi["expected_min"],
                                              "levels_x": levels_x, "levels_y": levels_y,
                                              "table": table.tolist(), "flags": flags}
            base["planned_method"] = method
            used_method, applied, reason = _select_method_with_fallbacks(q, method, 2, flags, "none")
            base["fallbacks_applied"] = applied
            if reason:
                base.update({"assumptions": base["assumption_diagnostics"], "method": None,
                             "status": "blocked", "reason": reason, "test": METHOD_TITLES.get(method, method)})
                results.append(base); continue
            if used_method not in ps.CATEGORICAL_METHODS or (used_method == "fisher_exact" and table.shape != (2, 2)):
                base.update({"assumptions": base["assumption_diagnostics"], "method": None,
                             "status": "blocked", "reason": f"fallback method {used_method} is invalid for this {table.shape} table",
                             "test": METHOD_TITLES.get(method, method)})
                results.append(base); continue
            base["method"] = used_method; base["test"] = METHOD_TITLES.get(used_method, used_method)
            if used_method == "chi_square":
                base["statistic_name"] = "chi-square"; base["statistic"] = comp_chi["chi2"]
                base["df"] = comp_chi["df"]; base["p_raw"] = comp_chi["p"]
                n = float(table.sum())
                v = math.sqrt(comp_chi["chi2"] / (n * (min(table.shape) - 1))) if min(table.shape) > 1 else None
                vci = _bootstrap_categorical_v(table, seed=seed)
                base["effect_size"] = {"name": "Cramer's V", "value": v, "ci95": vci.get("ci95"),
                                        "ci_method": vci.get("method"), "ci_status": vci.get("status")}
            else:
                odds, p_fisher = st.fisher_exact(table)
                base["statistic_name"] = "odds ratio"; base["statistic"] = float(odds)
                base["df"] = None; base["p_raw"] = float(p_fisher)
                or_est, or_ci, or_note = _fisher_or_ci(table)
                base["effect_size"] = {"name": "odds ratio", "value": or_est, "ci95": or_ci,
                                        "ci_note": or_note}
            base["assumptions"] = {"expected_counts": comp_chi["expected_min"], "flags": flags}
            if applied:
                changes.append({"type": "planned_fallback", "question": qid, "steps": applied})
            base["alpha"] = alpha
            base["_p_for_conclusion"] = base.get("p_raw")
            base["_effect_value_for_conclusion"] = _effect_value(base.get("effect_size"))
            base["status"] = "ok" if base.get("p_raw") is not None else "blocked"
            if base.get("p_raw") is None:
                base["reason"] = "categorical test did not produce a p-value"
            results.append(base)
            assumptions_root.append({"question": qid, "id": qid, "type": qtype, "test": base["test"],
                                     "assumptions": base.get("assumptions")})
            continue

    # Top-level multiplicity across primary/inferential questions.
    top_multi = plan.get("multiple_comparison") or plan.get("multiplicity") or "none"
    inferentials = [r for r in results if r.get("status") == "ok" and isinstance(r.get("p_raw"), (int, float))]
    if inferentials and str(top_multi).lower() in ("holm", "bh"):
        pvals = [float(r["p_raw"]) for r in inferentials]
        adjusted = sc.holm(pvals) if str(top_multi).lower() == "holm" else sc.bh(pvals)
        for r, adj in zip(inferentials, adjusted):
            r["p_adjusted"] = adj
            r["p_adjustment"] = str(top_multi).lower()
            r["conclusion"] = _conclusion(r, adjusted_p=adj)
    else:
        for r in results:
            if r.get("status") == "ok" and "p_raw" in r:
                r["p_adjusted"] = r.get("p_raw")
                r["p_adjustment"] = "none"
            if r.get("status") == "ok" and not r.get("conclusion"):
                r["conclusion"] = _conclusion(r, adjusted_p=r.get("p_adjusted"))
    # For questions that were blocked before p, no conclusion.
    for r in results:
        if r.get("status") == "blocked" and not r.get("conclusion") and r.get("reason"):
            r["conclusion"] = None
    # primary result: first explicit primary that is ok, else first ok inferential, else first.
    prim = next((r for r in results if r.get("role") == "primary" and r.get("status") == "ok"), None)
    if prim is None:
        prim = next((r for r in results if r.get("status") == "ok" and r.get("p_raw") is not None), None)
    primary = _primary_summary(prim) if prim else None
    return {
        "analysis_results": results,
        "primary_result": primary,
        "assumptions": assumptions_root,
        "failures": failures + [{"question": r.get("id"), "reason": r.get("reason")}
                                for r in results if r.get("status") == "blocked" and r.get("reason")],
        "uncertainties": uncertainties,
        "change_records": changes,
        "data_quality": data_quality,
        "seed": seed,
        "multiple_comparison": top_multi,
    }


def _primary_summary(r: dict[str, Any] | None) -> dict[str, Any] | None:
    if not r:
        return None
    out = {
        "id": r.get("id"),
        "type": r.get("type"),
        "test": r.get("test"),
        "method": r.get("method"),
        "statistic_name": r.get("statistic_name"),
        "statistic": r.get("statistic"),
        "df": r.get("df"),
        "p_raw": r.get("p_raw"),
        "p_adjusted": r.get("p_adjusted"),
        "p_adjustment": r.get("p_adjustment"),
        "effect_size": r.get("effect_size"),
        "alpha": r.get("alpha", ALPHA),
        "n": r.get("n"),
        "n_pairs": r.get("n_pairs"),
        "group_n": r.get("group_n"),
        "group_order": r.get("group_order"),
        "mean_difference": r.get("mean_difference"),
        "conclusion": r.get("conclusion"),
        "status": r.get("status"),
        "reason": r.get("reason"),
    }
    return out


def _conclusion(r: dict[str, Any], adjusted_p: Any = None) -> str:
    p = adjusted_p if adjusted_p is not None else r.get("p_adjusted", r.get("p_raw"))
    alpha = r.get("alpha", ALPHA)
    effect = r.get("effect_size") or {}
    name = effect.get("name")
    value = effect.get("value")
    ci = effect.get("ci95")
    ci_text = f"95% CI [{fmt_value(ci[0])}, {fmt_value(ci[1])}]" if isinstance(ci, (list, tuple)) and len(ci) == 2 else "CI unavailable"
    p_text_value = p_text(p)
    significant = bool(isinstance(p, (int, float)) and p < alpha)
    ev = ("evidence against the null" if significant else "no evidence against the null at this alpha")
    lead = {
        "student_t": "Student t-test", "welch_t": "Welch t-test", "mann_whitney_u": "Mann-Whitney U",
        "anova_oneway": "one-way ANOVA", "welch_anova": "Welch ANOVA", "kruskal_wallis": "Kruskal-Wallis",
        "pearson_r": "Pearson correlation", "spearman_rho": "Spearman correlation",
        "paired_t": "paired t-test", "wilcoxon_signed_rank": "Wilcoxon signed-rank",
        "chi_square": "Pearson chi-square", "fisher_exact": "Fisher exact",
    }.get(r.get("method"), r.get("test") or "test")
    text = f"{lead}: {p_text_value}; effect {name} = {fmt_value(value)} ({ci_text}); {ev}."
    if r.get("type") in ("group_compare",) and r.get("group_order") and r.get("group_n"):
        labels = r["group_order"].get("labels") or []
        if labels:
            text += f" Groups: {', '.join(str(x) for x in labels)}."
    text += " This is an association in the observed data, not proof of causation; check assumptions and uncertainty."
    if not significant:
        text += " Non-significance does not establish equivalence."
    if r.get("fallbacks_applied"):
        text += f" The planned method was changed by a predeclared fallback: {r['fallbacks_applied']}."
    return text
