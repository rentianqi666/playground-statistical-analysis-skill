#!/usr/bin/env python3
"""v5 independent verifier: re-read raw data and verify the final result.

It does not import the analyzer's execution/statistics modules. It recomputes
statistics with scipy/numpy and writes verification.json. With an explicit
--update-result (the default), it updates the verification/status fields of
result.json after all checks.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from lib import contract_result as cr  # noqa: E402
from lib import plan_schema as ps  # noqa: E402
from lib import verify_math as vm  # noqa: E402

NA_VALUES = {
    "", "na", "n/a", "n.a.", "nan", "null", "none", "nil", "missing", "?",
    "-", "--", ".", "空", "缺失", "无", "#n/a", "not available", "not measured",
}
TWO_GROUP = {"student_t", "welch_t", "mann_whitney_u"}
MULTI_GROUP = {"anova_oneway", "welch_anova", "kruskal_wallis"}
GROUP_METHODS = TWO_GROUP | MULTI_GROUP
CORR_METHODS = {"pearson_r", "spearman_rho"}
PAIRED_METHODS = {"paired_t", "wilcoxon_signed_rank"}
CAT_METHODS = {"chi_square", "fisher_exact"}


def norm_key(value: Any) -> str:
    text = str(value).strip().lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", text)
    return re.sub(r"_+", "_", text).strip("_")


def label_value(value: Any) -> str:
    if isinstance(value, (np.integer, int)):
        return str(int(value))
    if isinstance(value, (np.floating, float)):
        f = float(value)
        if math.isfinite(f) and f.is_integer():
            return str(int(f))
        return format(f, ".12g")
    return str(value).strip()


def natural_labels(labels: list[str]) -> list[str]:
    def key(label: str):
        try:
            return (0, float(label), label)
        except Exception:
            return (1, 0.0, label)
    return sorted(labels, key=key)


def resolve_column(name: Any, columns: list[str], aliases: dict[str, str] | None) -> str | None:
    if name is None:
        return None
    name = str(name).strip()
    if name in columns:
        return name
    nk = norm_key(name)
    if aliases:
        cand = aliases.get(nk)
        if cand in columns:
            return cand
    for col in columns:
        if norm_key(col) == nk:
            return col
    return None


def json_finite(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): json_finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_finite(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    return value


def num_close(a: Any, b: Any, rel: float = 1e-5, abs_tol: float = 1e-12) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if math.isnan(fa) or math.isnan(fb) or math.isinf(fa) or math.isinf(fb):
        return False
    if fa == fb:
        return True
    return abs(fa - fb) <= max(abs_tol, rel * max(abs(fa), abs(fb)))


def lists_close(a: Any, b: Any, rel: float = 1e-5, abs_tol: float = 1e-9) -> bool:
    if isinstance(a, list) or isinstance(b, list):
        if not isinstance(a, list) or not isinstance(b, list) or len(a) != len(b):
            return False
        return all(num_close(x, y, rel, abs_tol) for x, y in zip(a, b))
    return num_close(a, b, rel, abs_tol)


class Checks:
    def __init__(self):
        self.items: list[dict[str, Any]] = []

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.items.append({"name": name, "status": status, "detail": detail[:4000]})

    def passed(self) -> bool:
        return not any(c["status"] == "fail" for c in self.items)

    def any_unverified(self) -> bool:
        return any(c["status"] == "unverified" for c in self.items)

    def summary(self) -> dict[str, Any]:
        return {"pass": sum(1 for c in self.items if c["status"] == "pass"),
                "fail": sum(1 for c in self.items if c["status"] == "fail"),
                "unverified": sum(1 for c in self.items if c["status"] == "unverified"),
                "total": len(self.items)}


def _read_delimited_independent(path: str, header_policy: str, columns: list[str],
                                delimiter: str | None, encoding: str | None) -> tuple[pd.DataFrame, dict[str, Any]]:
    sep = delimiter
    if not sep or str(sep).lower() in ("whitespace", "space", ""):
        sep = r"\s+"
    frame = pd.read_csv(path, sep=sep, engine="python", header=None, dtype=str,
                        keep_default_na=False, na_filter=False, encoding=encoding or "utf-8")
    header_row = None
    if header_policy == "header":
        if frame.shape[0] == 0:
            raise RuntimeError("empty data file")
        header_row = [str(v).strip() for v in frame.iloc[0].tolist()]
        frame = frame.iloc[1:].reset_index(drop=True)
    if frame.shape[1] != len(columns):
        raise RuntimeError(f"raw column count {frame.shape[1]} != expected {len(columns)}")
    frame.columns = columns
    return frame, {"header_row": header_row, "delimiter_used": sep}


def _normalize_missing_raw(frame: pd.DataFrame, extra_codes: Any = None) -> pd.DataFrame:
    out = frame.copy()
    extra_text: set[str] = set()
    extra_numeric: set[float] = set()
    if extra_codes:
        for token in (extra_codes if isinstance(extra_codes, (list, tuple, set)) else [extra_codes]):
            if token is None:
                continue
            if isinstance(token, (int, float, np.number)) and not isinstance(token, bool):
                if math.isfinite(float(token)):
                    extra_numeric.add(float(token))
                    extra_text.add(format(float(token), ".12g").lower())
                continue
            text = str(token).strip()
            if not text:
                continue
            extra_text.add(text.lower())
            try:
                value = float(text)
                if math.isfinite(value):
                    extra_numeric.add(value)
            except ValueError:
                pass
    for col in out.columns:
        if pd.api.types.is_numeric_dtype(out[col]):
            if extra_numeric:
                out[col] = out[col].mask(out[col].isin(extra_numeric))
            continue
        def clean_one(value: Any) -> Any:
            if value is None:
                return np.nan
            if isinstance(value, float) and math.isnan(value):
                return np.nan
            text = str(value).strip()
            low = text.lower()
            if text == "" or low in NA_VALUES or low in extra_text:
                return np.nan
            if extra_numeric:
                try:
                    if float(text) in extra_numeric:
                        return np.nan
                except ValueError:
                    pass
            return text
        out[col] = out[col].map(clean_one)
    return out


def load_raw_independent(result: dict[str, Any], bootstrap: dict[str, Any], plan: dict[str, Any],
                         checks: Checks) -> tuple[pd.DataFrame | None, dict[str, Any]]:
    prov = result.get("input_provenance") or {}
    path = prov.get("source_path")
    if not path or not Path(path).is_file():
        checks.add("raw source exists", "fail", f"source_path missing or not a file: {path}")
        return None, {}
    columns = prov.get("columns") or [c.get("name") for c in (bootstrap.get("data") or {}).get("columns") or []]
    header_policy = prov.get("header_policy") or (plan.get("data") or {}).get("header_policy") or "no_header"
    if header_policy not in ("header", "no_header"):
        header_policy = "no_header"
    ext = Path(path).suffix.lower()
    loader_meta = prov.get("loader_meta") or {}
    extra_codes = prov.get("missing_codes") or []
    info: dict[str, Any] = {"path": path, "ext": ext, "header_policy": header_policy}
    try:
        if ext in (".db", ".sqlite", ".sqlite3"):
            table = ((prov.get("sqlite_table_selection") or {}).get("selected")
                     or (plan.get("data") or {}).get("table") or loader_meta.get("table"))
            if not table:
                raise RuntimeError("sqlite table not recorded")
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                frame = pd.read_sql_query(f'SELECT * FROM "{table}"', conn)
            finally:
                conn.close()
            columns_read = [str(c) for c in frame.columns]
            if columns and columns_read != columns:
                raise RuntimeError(f"sqlite columns differ: raw={columns_read} expected={columns}")
            info["table"] = table
            info["header_row"] = None
            frame = _normalize_missing_raw(frame, extra_codes)
        elif ext in (".csv", ".tsv", ".txt", ".data"):
            frame, meta = _read_delimited_independent(path, header_policy, columns,
                                                      loader_meta.get("delimiter"), loader_meta.get("encoding"))
            frame = _normalize_missing_raw(frame, extra_codes)
            info.update(meta)
        elif ext in (".xls", ".xlsx"):
            sheet = loader_meta.get("sheet")
            raw = pd.read_excel(path, sheet_name=sheet if sheet else 0, header=None, dtype=str)
            header_row = None
            if header_policy == "header":
                header_row = [str(v).strip() for v in raw.iloc[0].tolist()]
                raw = raw.iloc[1:].reset_index(drop=True)
            if raw.shape[1] != len(columns):
                raise RuntimeError(f"excel column count {raw.shape[1]} != expected {len(columns)}")
            raw.columns = columns
            frame = _normalize_missing_raw(raw, extra_codes)
            info["header_row"] = header_row
        elif ext == ".json":
            raw_obj = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(raw_obj, list):
                if raw_obj and all(isinstance(x, dict) for x in raw_obj):
                    frame = pd.DataFrame(raw_obj)
                else:
                    rows = raw_obj
                    header_row = rows[0] if header_policy == "header" else None
                    rows = rows[1:] if header_policy == "header" else rows
                    frame = pd.DataFrame(rows, columns=columns)
                    info["header_row"] = header_row
            elif isinstance(raw_obj, dict):
                keys = [k for k, v in raw_obj.items() if isinstance(v, list)]
                if not keys:
                    raise RuntimeError("JSON is not tabular")
                frame = pd.DataFrame(raw_obj[max(keys, key=lambda k: len(raw_obj[k]))])
            else:
                raise RuntimeError("JSON is not tabular")
            if list(frame.columns) != columns:
                # fall back to positional columns if JSON records do not name the same fields
                if frame.shape[1] == len(columns):
                    frame.columns = columns
                else:
                    raise RuntimeError("JSON columns differ from recorded columns")
            frame = _normalize_missing_raw(frame, extra_codes)
        else:
            raise RuntimeError(f"unsupported raw extension: {ext}")
    except Exception as exc:
        checks.add("raw data re-read", "fail", f"{type(exc).__name__}: {exc}")
        return None, info
    info["raw_rows_read"] = int(len(frame))
    info["raw_sha256"] = hash_file(path)
    if prov.get("source_sha256") and info["raw_sha256"] != prov.get("source_sha256"):
        checks.add("source sha256", "fail", f"recorded={prov.get('source_sha256')} actual={info['raw_sha256']}")
    else:
        checks.add("source sha256", "pass", info["raw_sha256"])
    # Header-policy plausibility check for delimited files.
    if ext in (".csv", ".tsv", ".txt", ".data"):
        checks.add("header policy evidence", *_header_policy_check(path, header_policy, loader_meta.get("delimiter"), info))
    else:
        checks.add("header policy evidence", "pass", f"{ext} has explicit names / SQLite columns"
                   if ext in (".db", ".sqlite", ".sqlite3", ".xls", ".xlsx") else "not applicable")
    if info.get("header_row") is not None and columns:
        # The adapter may de-duplicate or strip header names; compare normalized forms.
        norm_header = [norm_key(x) for x in info["header_row"]]
        norm_cols = [norm_key(x) for x in columns]
        checks.add("header names preserved", "pass" if [x for x in norm_header if x] == norm_cols[:len(frame.columns)] or
                   len(norm_header) == len(norm_cols) else "unverified",
                   f"raw header={info['header_row'][:8]} columns={columns[:8]}")
    return frame, info


def hash_file(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _header_policy_check(path: str, policy: str, delimiter: str | None, info: dict[str, Any]) -> tuple[str, str]:
    try:
        sep = delimiter
        if not sep or str(sep).lower() in ("whitespace", "space", ""):
            sep = r"\s+"
        raw = pd.read_csv(path, sep=sep, engine="python", header=None, dtype=str,
                          keep_default_na=False, na_filter=False)
        if raw.shape[0] < 2:
            return "unverified", "too few rows to infer a header"
        def numeric_token(v: Any) -> bool:
            text = str(v).strip()
            if text.lower() in NA_VALUES:
                return False
            try:
                float(text)
                return True
            except ValueError:
                return False
        first = raw.iloc[0].tolist()
        rest = raw.iloc[1:]
        numeric_cols = []
        for ci in range(raw.shape[1]):
            vals = [v for v in rest.iloc[:, ci].tolist() if str(v).strip() != ""]
            if vals and sum(1 for v in vals if numeric_token(v)) / len(vals) >= 0.8:
                numeric_cols.append(ci)
        if not numeric_cols:
            return "unverified", "no numeric-dominant columns; header/missing-row policy not mechanically checkable"
        first_numeric = [numeric_token(first[ci]) for ci in numeric_cols]
        if policy == "header":
            ok = any(not x for x in first_numeric)
            return ("pass" if ok else "fail",
                    f"header policy={policy}; numeric-dominant first cells numeric={first_numeric}")
        if policy == "no_header":
            ok = all(first_numeric)
            return ("pass" if ok else "fail",
                    f"header policy={policy}; numeric-dominant first cells numeric={first_numeric}")
        return "unverified", f"unknown header policy {policy}"
    except Exception as exc:
        return "unverified", f"{type(exc).__name__}: {exc}"


def apply_derive_independent(frame: pd.DataFrame, derive: Any) -> pd.DataFrame:
    out = frame.copy()
    if not derive:
        return out
    if isinstance(derive, dict):
        derive = [derive]
    for rule in derive:
        if not isinstance(rule, dict):
            continue
        new_col = rule.get("new_column") or rule.get("new") or rule.get("name")
        source = rule.get("from") or rule.get("column") or rule.get("source")
        bins = rule.get("bins")
        labels = rule.get("labels")
        if not new_col or not source or not bins or source not in out.columns:
            continue
        values = pd.to_numeric(out[source], errors="coerce")
        new = pd.cut(values, bins=bins, labels=labels if labels else None,
                     right=bool(rule.get("right", False)), include_lowest=bool(rule.get("include_lowest", True)))
        out[str(new_col)] = new.astype("string").str.strip()
        out.loc[out[str(new_col)].isin(["<NA>", "nan"]), str(new_col)] = np.nan
    return out


def coerce_num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def expected_group_labels(values: pd.Series, preferred: Any = None) -> list[str]:
    available = {label_value(v) for v in values.dropna().tolist()}
    if preferred:
        pref_list = []
        if isinstance(preferred, dict):
            for key in ("labels", "levels", "order", "values"):
                if isinstance(preferred.get(key), list):
                    pref_list = [label_value(x) for x in preferred[key]]
                    break
        elif isinstance(preferred, list):
            pref_list = [label_value(x) for x in preferred]
        if pref_list:
            used = []
            for p in pref_list:
                if p in available and p not in used:
                    used.append(p)
                else:
                    hit = next((a for a in available if a.lower() == p.lower() or p.lower() in a.lower()), None)
                    if hit and hit not in used:
                        used.append(hit)
            if used:
                return used + [v for v in natural_labels(list(available)) if v not in used]
    return natural_labels(list(available))


def normalize_fallbacks(value: Any) -> list[dict[str, Any]]:
    out = []
    if isinstance(value, dict):
        for condition, method in value.items():
            if isinstance(method, dict):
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


def required_conditions(method: str) -> list[str]:
    if method == "student_t":
        return ["zero_variance", "variance_not_equal", "normality_not_met"]
    if method == "welch_t":
        return ["zero_variance", "normality_not_met"]
    if method == "anova_oneway":
        return ["zero_variance", "variance_not_equal", "normality_not_met"]
    if method == "welch_anova":
        return ["zero_variance", "normality_not_met"]
    if method == "paired_t":
        return ["zero_variance", "normality_not_met"]
    if method == "chi_square":
        return ["expected_counts_below_5"]
    if method == "fisher_exact":
        return ["not_2x2"]
    return []


def _fallback_matches(item_condition: str, condition: str) -> bool:
    a = item_condition.lower().strip().replace(" ", "_")
    b = condition.lower().strip().replace(" ", "_")
    if a == b:
        return True
    if a == "normality" and b == "normality_not_met":
        return True
    if a in ("variance", "heteroscedasticity") and b == "variance_not_equal":
        return True
    if a in ("expected_counts", "low_expected_counts") and b == "expected_counts_below_5":
        return True
    return False


def check_method_chain(q: dict[str, Any], result_q: dict[str, Any], flags: dict[str, bool],
                       allowed_methods: set[str], checks: Checks, qid: str, group_count: int | None = None) -> None:
    planned = q.get("method")
    used = result_q.get("method")
    if not planned:
        checks.add(f"{qid} method predeclared", "fail", "plan has no method")
        return
    if planned not in ps.ALL_METHODS:
        checks.add(f"{qid} method predeclared", "fail", f"unsupported planned method {planned}")
        return
    if planned not in allowed_methods:
        checks.add(f"{qid} method allowed for question", "fail", f"{planned} not allowed for {allowed_methods}")
        return
    if result_q.get("planned_method") != planned:
        checks.add(f"{qid} planned method echoed", "fail",
                   f"plan={planned} result={result_q.get('planned_method')}")
    else:
        checks.add(f"{qid} planned method echoed", "pass", planned)
    current = planned
    fallbacks = normalize_fallbacks(q.get("fallbacks"))
    steps = result_q.get("fallbacks_applied") or []
    chain_ok = True
    for i, step in enumerate(steps):
        frm, to, cond = step.get("from"), step.get("to"), step.get("condition")
        if frm != current:
            chain_ok = False
            checks.add(f"{qid} fallback chain {i}", "fail", f"expected from={current}, got {frm}")
            break
        if cond not in required_conditions(current):
            chain_ok = False
            checks.add(f"{qid} fallback chain {i}", "fail", f"condition {cond} is not a precondition of {current}")
            break
        if not flags.get(cond):
            chain_ok = False
            checks.add(f"{qid} fallback chain {i}", "fail", f"condition {cond} was not triggered by diagnostics")
            break
        declared = [x for x in fallbacks if _fallback_matches(x["condition"], cond) and x["method"] == to]
        if not declared:
            chain_ok = False
            checks.add(f"{qid} fallback chain {i}", "fail", f"fallback {cond}->{to} was not declared in the plan")
            break
        if to not in ps.ALL_METHODS or to not in allowed_methods:
            chain_ok = False
            checks.add(f"{qid} fallback chain {i}", "fail", f"fallback target {to} invalid for question")
            break
        if group_count is not None:
            valid = (group_count == 2 and to in TWO_GROUP) or (group_count >= 3 and to in MULTI_GROUP)
            if not valid:
                chain_ok = False
                checks.add(f"{qid} fallback chain {i}", "fail", f"fallback target {to} invalid for {group_count} groups")
                break
        current = to
    if chain_ok:
        if current != used:
            checks.add(f"{qid} fallback chain ends at used method", "fail", f"chain ends {current}; result method {used}")
        else:
            remaining = [c for c in required_conditions(current) if flags.get(c)]
            checks.add(f"{qid} method assumptions resolved", "pass" if not remaining else "fail",
                       f"used={current}; remaining triggered conditions={remaining}")
    else:
        if result_q.get("method") != planned:
            checks.add(f"{qid} method chain consistency", "fail", f"method={used}, plan={planned}")


def flags_for_group(arrays: dict[str, np.ndarray], normality_rule: str) -> dict[str, bool]:
    n_vals = {k: int(v.size) for k, v in arrays.items()}
    all30 = bool(n_vals) and all(n >= 30 for n in n_vals.values())
    all_normal = True
    for arr in arrays.values():
        if arr.size < 3:
            all_normal = False
        elif arr.size <= 5000:
            try:
                if not (float(st.shapiro(arr).pvalue) > 0.05):
                    all_normal = False
            except Exception:
                all_normal = False
        else:
            try:
                if not (float(st.normaltest(arr).pvalue) > 0.05):
                    all_normal = False
            except Exception:
                all_normal = False
    if normality_rule == "clt_n30" and all30:
        normal_flag = False
    elif normality_rule == "none":
        normal_flag = False
    else:
        normal_flag = not all_normal
    try:
        vals = [v for v in arrays.values() if v.size >= 2]
        var_flag = not bool(st.levene(*vals, center="median").pvalue > 0.05) if len(vals) >= 2 else True
    except Exception:
        var_flag = True
    zero_flag = any(v.size >= 2 and float(np.var(v, ddof=1)) == 0.0 for v in arrays.values())
    return {"normality_not_met": normal_flag, "variance_not_equal": var_flag, "zero_variance": zero_flag}


def flags_for_paired(x: np.ndarray, y: np.ndarray, normality_rule: str) -> dict[str, bool]:
    diff = x - y
    n = diff.size
    try:
        if n >= 3:
            p = float(st.shapiro(diff).pvalue) if n <= 5000 else float(st.normaltest(diff).pvalue)
            normal = p > 0.05
        else:
            normal = False
    except Exception:
        normal = False
    if normality_rule == "clt_n30" and n >= 30:
        normal_flag = False
    elif normality_rule == "none":
        normal_flag = False
    else:
        normal_flag = not normal
    zero = n < 2 or float(np.std(diff, ddof=1)) <= 0 if n else True
    return {"normality_not_met": normal_flag, "zero_variance": zero}


def flags_for_categorical(table: np.ndarray) -> dict[str, bool]:
    try:
        _, _, _, expected = st.chi2_contingency(table, correction=False)
        expected_min = float(expected.min())
    except Exception:
        expected_min = float("nan")
    return {"expected_counts_below_5": bool(math.isfinite(expected_min) and expected_min < 5),
            "not_2x2": bool(table.shape != (2, 2))}


def computed_group_stats(arrays: dict[str, np.ndarray], labels: list[str], method: str, seed: int) -> dict[str, Any]:
    groups = [arrays[l] for l in labels]
    out: dict[str, Any] = {}
    if method == "student_t":
        node = st.ttest_ind(groups[0], groups[1], equal_var=True)
        out.update({"statistic": float(node.statistic), "df": int(groups[0].size + groups[1].size - 2),
                    "p": float(node.pvalue)})
        out["effect"] = vm.hedges_g(groups[0], groups[1])
        out["mean_difference"] = vm.mean_diff_pooled(groups[0], groups[1])
    elif method == "welch_t":
        node = st.ttest_ind(groups[0], groups[1], equal_var=False)
        n1, n2 = groups[0].size, groups[1].size
        s1, s2 = float(np.std(groups[0], ddof=1)), float(np.std(groups[1], ddof=1))
        df = (s1 ** 2 / n1 + s2 ** 2 / n2) ** 2 / ((s1 ** 2 / n1) ** 2 / (n1 - 1) + (s2 ** 2 / n2) ** 2 / (n2 - 1))
        out.update({"statistic": float(node.statistic), "df": float(df), "p": float(node.pvalue)})
        out["effect"] = vm.hedges_g(groups[0], groups[1])
        out["mean_difference"] = vm.mean_diff_welch(groups[0], groups[1])
    elif method == "mann_whitney_u":
        node = st.mannwhitneyu(groups[0], groups[1], alternative="two-sided")
        out.update({"statistic": float(node.statistic), "df": None, "p": float(node.pvalue)})
        out["effect"] = vm.rank_biserial(groups[0], groups[1])
    elif method == "anova_oneway":
        node = st.f_oneway(*groups)
        n_total = sum(g.size for g in groups)
        out.update({"statistic": float(node.statistic), "df": [len(groups) - 1, int(n_total - len(groups))],
                    "p": float(node.pvalue)})
        out["effect"] = {"name": "eta squared", "value": vm.eta_squared(groups),
                         "ci95": vm.eta_ci(groups, seed)}
    elif method == "welch_anova":
        node = vm.welch_anova(groups)
        out.update({"statistic": node["F"], "df": [node["df1"], node["df2"]], "p": node["p"]})
        out["effect"] = {"name": "eta squared", "value": vm.eta_squared(groups),
                         "ci95": vm.eta_ci(groups, seed)}
    elif method == "kruskal_wallis":
        node = st.kruskal(*groups)
        out.update({"statistic": float(node.statistic), "df": len(groups) - 1, "p": float(node.pvalue)})
        out["effect"] = {"name": "epsilon squared", "value": vm.epsilon_squared(groups),
                         "ci95": vm.epsilon_ci(groups, seed)}
    else:
        raise RuntimeError(f"unsupported group method {method}")
    return out


def posthoc_expected(arrays: dict[str, np.ndarray], labels: list[str], method: str, policy: str) -> dict[str, Any] | None:
    if policy in ("none", "null", "false", "", None):
        return None
    k = len(labels)
    pairs = []
    for i in range(k):
        for j in range(i + 1, k):
            a, b = arrays[labels[i]], arrays[labels[j]]
            pair = [labels[i], labels[j]]
            if policy in ("tukey", "tukey_hsd") and method == "anova_oneway":
                continue
            equal_var = method == "anova_oneway" and policy not in ("welch_holm", "welch")
            ttest = st.ttest_ind(a, b, equal_var=equal_var)
            mw = st.mannwhitneyu(a, b, alternative="two-sided")
            pairs.append({
                "pair": pair,
                "t": float(ttest.statistic),
                "p": float(ttest.pvalue),
                "mean_difference": vm.mean_diff_pooled(a, b) if equal_var else vm.mean_diff_welch(a, b),
                "effect_size": vm.hedges_g(a, b),
                "mann_whitney": {"U": float(mw.statistic), "p": float(mw.pvalue)},
                "rank_biserial": vm.rank_biserial(a, b),
                "p_holm_basis": "mann_whitney" if method == "kruskal_wallis" else "t_test",
            })
    if method == "anova_oneway" and policy in ("tukey", "tukey_hsd"):
        # Tukey-Kramer via the studentized range, same formula as the analyzer.
        n_total = sum(g.size for g in arrays.values())
        df_error = n_total - k
        mse = sum((g.size - 1) * float(np.var(g, ddof=1)) for g in arrays.values()) / df_error
        q_crit = float(st.studentized_range.ppf(0.95, k, df_error))
        results = []
        for i in range(k):
            for j in range(i + 1, k):
                a, b = arrays[labels[i]], arrays[labels[j]]
                se = math.sqrt(mse / 2.0 * (1.0 / a.size + 1.0 / b.size))
                diff = float(np.mean(a)) - float(np.mean(b))
                q = abs(diff) / se
                p = float(st.studentized_range.sf(q, k, df_error))
                results.append({"pair": [labels[i], labels[j]], "difference": diff, "q": q,
                                "p_tukey": p, "ci95": [diff - q_crit * se, diff + q_crit * se]})
        return {"method": "tukey", "pairs": results}
    if not pairs:
        return None
    basis_p = [x["mann_whitney"]["p"] if x["p_holm_basis"] == "mann_whitney" else x["p"]
               for x in pairs]
    adjusted = vm.holm(basis_p)
    for item, adj in zip(pairs, adjusted):
        item["p_holm"] = adj
    return {"method": policy, "pairs": pairs}


def expected_grouped_subsets(q: dict[str, Any], plan: dict[str, Any], frame: pd.DataFrame, columns: list[str],
                            aliases: dict[str, str] | None) -> dict[str, Any] | None:
    # Reconstruct the analysis subset exactly as documented for the plan.
    group_col = resolve_column(q.get("group"), columns, aliases)
    outcome = resolve_column(q.get("outcome"), columns, aliases)
    if group_col is None or outcome is None:
        return None
    # duplicate policy
    top_policy = plan.get("duplicate_policy") or (plan.get("clean") or {}).get("duplicate_policy") or "preserve_and_report"
    dup_policy = q.get("duplicate_policy") or top_policy
    qframe = frame
    if dup_policy == "exclude_exact_rows":
        qframe = qframe.drop_duplicates().reset_index(drop=True)
    y = coerce_num(qframe[outcome])
    tmp = qframe.assign(__v5_y=y)
    tmp = tmp[tmp[["__v5_y", group_col]].notna().all(axis=1)]
    if tmp.empty:
        return None
    tmp = tmp.assign(__v5_group=[label_value(v) for v in tmp[group_col]])
    observed = natural_labels(list(pd.unique(tmp["__v5_group"])))
    # plan group_order resolution
    preferred = None
    for key, value in (plan.get("group_order") or {}).items():
        if resolve_column(key, columns, aliases) == group_col:
            preferred = value
            break
    labels = expected_group_labels(tmp["__v5_group"], preferred)
    arrays = {label: tmp.loc[tmp["__v5_group"] == label, "__v5_y"].to_numpy(dtype=float) for label in labels}
    return {"outcome": outcome, "group": group_col, "frame": tmp, "labels": labels, "arrays": arrays,
            "n": int(len(tmp)), "group_n": {k: int(v.size) for k, v in arrays.items()},
            "duplicates_removed": int(len(frame) - len(qframe)) if dup_policy == "exclude_exact_rows" else 0}


def compare_effect(result_effect: dict[str, Any], expected: dict[str, Any], checks: Checks, qid: str,
                   rel: float = 1e-5) -> None:
    val_ok = num_close(result_effect.get("value"), expected.get("value"), rel=rel, abs_tol=1e-9)
    ci_ok = lists_close(result_effect.get("ci95"), expected.get("ci95"), rel=rel, abs_tol=1e-9)
    checks.add(f"{qid} effect value", "pass" if val_ok else "fail",
               f"result={(result_effect or {}).get('value')} recomputed={expected.get('value')}")
    checks.add(f"{qid} effect CI", "pass" if ci_ok else "fail",
               f"result={(result_effect or {}).get('ci95')} recomputed={expected.get('ci95')}")
    if result_effect.get("name") and expected.get("name"):
        checks.add(f"{qid} effect name", "pass" if result_effect.get("name") == expected.get("name") else "fail",
                   f"result={result_effect.get('name')} recomputed={expected.get('name')}")


def verify_result(work_dir: Path, output_dir: Path) -> tuple[int, dict[str, Any] | None, list[dict[str, Any]]]:
    checks = Checks()
    result_path = output_dir / "result.json"
    bootstrap_path = work_dir / "bootstrap.json"
    plan_path = output_dir / "analysis_plan.json"
    if not plan_path.is_file():
        plan_path = work_dir / "analysis_plan.json"
    if not result_path.is_file():
        checks.add("result.json re-read", "fail", "result.json not found")
        return 2, None, checks.items
    if not bootstrap_path.is_file():
        checks.add("bootstrap present", "fail", "bootstrap.json not found")
        return 2, None, checks.items
    # Strict JSON: reject NaN/Infinity at parse time.
    def bad_constant(value: str):
        raise ValueError(f"non-finite JSON value: {value}")
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"), parse_constant=bad_constant)
        checks.add("strict result.json re-read", "pass", "valid JSON, no NaN/Infinity tokens")
    except Exception as exc:
        checks.add("strict result.json re-read", "fail", f"{type(exc).__name__}: {exc}")
        return 1, None, checks.items
    bootstrap = json.loads(bootstrap_path.read_text(encoding="utf-8"))
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else {}
    except Exception as exc:
        checks.add("analysis plan re-read", "fail", f"{type(exc).__name__}: {exc}")
        return 1, result, checks.items
    if not plan:
        checks.add("analysis plan present", "fail", "analysis_plan.json missing or empty")
    else:
        checks.add("analysis plan present", "pass", f"{len(plan.get('research_questions') or [])} questions")
    contract = bootstrap.get("contract") or {}
    # Input and raw data
    raw, info = load_raw_independent(result, bootstrap, plan, checks)
    if raw is None:
        checks.add("raw data available for recomputation", "fail", "raw data could not be read")
        return 2, result, checks.items
    checks.add("raw row count matches result", "pass" if len(raw) == result.get("n_rows") else "fail",
               f"raw={len(raw)} result n_rows={result.get('n_rows')}")
    checks.add("raw row count matches bootstrap", "pass" if len(raw) == (bootstrap.get("data") or {}).get("n_rows_raw") else "fail",
               f"raw={len(raw)} bootstrap={(bootstrap.get('data') or {}).get('n_rows_raw')}")
    # duplicate / missing summary
    try:
        dup = int(raw.duplicated().sum())
        checks.add("duplicate count matches result", "pass" if dup == ((result.get("data_quality") or {}).get("n_exact_duplicate_rows")) else "fail",
                   f"raw_duplicates={dup} result={(result.get('data_quality') or {}).get('n_exact_duplicate_rows')}")
    except Exception as exc:
        checks.add("duplicate count matches result", "unverified", str(exc))
    # derive exactly as the plan
    derived = apply_derive_independent(raw, plan.get("derive") or plan.get("binning"))
    missing_cells = int(derived.isna().sum().sum())
    checks.add("missing cell count matches result",
               "pass" if missing_cells == ((result.get("data_quality") or {}).get("missing_cells")) else "fail",
               f"raw_missing={missing_cells} result={(result.get('data_quality') or {}).get('missing_cells')}")
    # Column aliases from the bootstrap (input metadata only).
    aliases = ((bootstrap.get("data") or {}).get("aliases") or {})
    # Contract
    required = contract.get("required_fields") or []
    fields_spec = contract.get("fields") or {}
    optional = [f for f in fields_spec if f not in required]
    contract_present = bool(contract.get("source") or fields_spec or required or contract.get("optional_fields"))
    missing = [f for f in required if f not in result]
    checks.add("contract required fields present", "pass" if not missing else "fail",
               f"missing={missing}" if missing else f"required={required}")
    report_missing = (result.get("contract_report") or {}).get("missing_required") or []
    checks.add("contract missing_required empty", "pass" if not report_missing else "fail",
               f"contract_report.missing_required={report_missing}")
    def _accepts_null(spec: dict[str, Any]) -> bool:
        typ = spec.get("type")
        return typ == "null" or (isinstance(typ, list) and "null" in typ)

    required_nulls = [f for f in required if f in result and result.get(f) is None
                      and not _accepts_null(fields_spec.get(f) or {})]
    checks.add("contract required values present", "pass" if not required_nulls else "fail",
               f"null required fields={required_nulls}")
    if required:
        for field in required:
            spec = fields_spec.get(field) or {}
            if field in result and not cr.type_ok(result[field], spec):
                checks.add(f"contract type {field}", "fail",
                           f"value={type(result[field]).__name__} spec={spec}")
        bad = [f for f in required if field_in_result(result, f) and not cr.type_ok(result.get(f), fields_spec.get(f) or {})]
        checks.add("contract type checks", "pass" if not bad else "fail", f"type issues={bad}")
    if contract_present:
        checks.add("contract present", "pass", f"source={contract.get('source')} raw_type={contract.get('raw_type')} "
                   f"required={len(required)} optional={len(optional)}")
        optional_present = [f for f in optional if f in result]
        bad_optional = [f for f in optional_present if not cr.type_ok(result.get(f), fields_spec.get(f) or {})]
        checks.add("contract optional field types", "pass" if not bad_optional else "fail",
                   f"optional_present={optional_present} bad={bad_optional}")
        nested_missing: list[str] = []
        nested_type_issues: list[str] = []
        for field, spec in fields_spec.items():
            if field in result and result.get(field) is not None:
                _validate_contract_nested(result[field], spec, field, nested_missing, nested_type_issues)
        checks.add("contract nested required fields", "pass" if not nested_missing else "fail",
                   f"missing={nested_missing[:20]}")
        checks.add("contract nested field types", "pass" if not nested_type_issues else "fail",
                   f"issues={nested_type_issues[:20]}")
        cr_report = result.get("contract_report") or {}
        checks.add("contract report nested missing", "pass" if not (cr_report.get("missing_required_nested")) else "fail",
                   f"report={cr_report.get('missing_required_nested')}")
        checks.add("contract report nested type issues", "pass" if not (cr_report.get("type_issues_nested")) else "fail",
                   f"report={cr_report.get('type_issues_nested')}")
    else:
        checks.add("contract present", "unverified", "no explicit output_contract was provided")
    # case identity
    checks.add("case_id consistent", "pass" if str(result.get("case_id")) == str(bootstrap.get("case_id")) else "fail",
               f"result={result.get('case_id')} bootstrap={bootstrap.get('case_id')}")
    # Questions
    plan_questions = plan.get("research_questions") or plan.get("analyses") or plan.get("questions") or []
    if isinstance(plan_questions, dict):
        plan_questions = [plan_questions]
    plan_by_id = {str(q.get("id")): q for q in plan_questions if isinstance(q, dict)}
    result_questions = result.get("analysis_results") or []
    plan_ids = list(plan_by_id)
    result_ids = [str(r.get("id")) for r in result_questions]
    checks.add("plan declares research questions", "pass" if plan_ids else "unverified",
               f"plan_ids={plan_ids}")
    missing_results = [qid for qid in plan_ids if qid not in result_ids]
    checks.add("all planned questions executed", "pass" if not missing_results else "fail",
               f"missing result records={missing_results}")
    independent_p = {}
    seed = int(result.get("seed") if isinstance(result.get("seed"), (int, float)) else 20260101)
    for rq in result_questions:
        qid = str(rq.get("id"))
        q = plan_by_id.get(qid)
        if not q:
            checks.add(f"{qid} plan match", "fail", "result question not present in plan")
            continue
        if rq.get("status") != "ok":
            checks.add(f"{qid} status", "unverified", f"status={rq.get('status')} reason={rq.get('reason')}")
            continue
        qtype = str(q.get("type") or "")
        planned = q.get("method")
        if qtype == "group_compare":
            data = expected_grouped_subsets(q, plan, derived, list(derived.columns), aliases)
            if data is None:
                checks.add(f"{qid} variables resolved", "fail", "outcome/group not resolvable")
                continue
            labels = data["labels"]
            arrays = data["arrays"]
            k = len(labels)
            method = rq.get("method")
            checks.add(f"{qid} method valid for group count", "pass" if ((k == 2 and method in TWO_GROUP) or (k >= 3 and method in MULTI_GROUP)) else "fail",
                       f"k={k} method={method}")
            rule = q.get("normality_rule") or plan.get("normality_rule") or "clt_n30"
            flags = flags_for_group(arrays, rule)
            check_method_chain(q, rq, flags, GROUP_METHODS, checks, qid, k)
            checks.add(f"{qid} n rows match", "pass" if data["n"] == rq.get("n") else "fail",
                       f"recomputed={data['n']} result={rq.get('n')}")
            checks.add(f"{qid} group counts match",
                       "pass" if json.dumps(data["group_n"], sort_keys=True) == json.dumps({str(k): int(v) for k, v in (rq.get("group_n") or {}).items()}, sort_keys=True) else "fail",
                       f"recomputed={data['group_n']} result={rq.get('group_n')}")
            checks.add(f"{qid} group order matches",
                       "pass" if labels == (rq.get("group_order") or {}).get("labels") else "fail",
                       f"recomputed={labels} result={(rq.get('group_order') or {}).get('labels')}")
            try:
                exp = computed_group_stats(arrays, labels, method, seed)
            except Exception as exc:
                checks.add(f"{qid} independent recomputation", "fail", f"{type(exc).__name__}: {exc}")
                continue
            checks.add(f"{qid} statistic", "pass" if num_close(exp.get("statistic"), rq.get("statistic"), 1e-5, 1e-9) else "fail",
                       f"recomputed={exp.get('statistic')} result={rq.get('statistic')}")
            checks.add(f"{qid} p-value", "pass" if num_close(exp.get("p"), rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                       f"recomputed={exp.get('p')} result={rq.get('p_raw')}")
            checks.add(f"{qid} df", "pass" if lists_close(exp.get("df"), rq.get("df"), 1e-6, 1e-8) else "fail",
                       f"recomputed={exp.get('df')} result={rq.get('df')}")
            compare_effect(rq.get("effect_size") or {}, exp.get("effect") or {}, checks, qid)
            if exp.get("mean_difference") and rq.get("mean_difference"):
                checks.add(f"{qid} mean difference", "pass" if num_close(exp["mean_difference"].get("estimate"), (rq.get("mean_difference") or {}).get("estimate"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['mean_difference'].get('estimate')} result={(rq.get('mean_difference') or {}).get('estimate')}")
            independent_p[qid] = exp.get("p")
            # Post-hoc p_holm (only the p values are independently checked here).
            if method in ps.MULTI_GROUP:
                policy = q.get("posthoc")
                if policy is None:
                    policy = q.get("multiple_comparison") or "holm"
                exp_ph = posthoc_expected(arrays, labels, method, policy)
                got_ph = rq.get("posthoc")
                if exp_ph is None:
                    checks.add(f"{qid} posthoc absence", "pass" if got_ph is None else "fail",
                               f"expected none, result has {bool(got_ph)}")
                elif got_ph is None:
                    checks.add(f"{qid} posthoc presence", "fail", "expected posthoc pairs, result has none")
                else:
                    exp_pairs = exp_ph.get("pairs") or []
                    got_pairs = (got_ph or {}).get("pairs") or []
                    if method == "anova_oneway" and str(policy).lower() in ("tukey", "tukey_hsd"):
                        ok = len(exp_pairs) == len(got_pairs)
                        detail = []
                        for x, y in zip(exp_pairs, got_pairs):
                            checks_pair = [
                                ("pair", x.get("pair") == y.get("pair")),
                                ("p_tukey", num_close(x.get("p_tukey"), y.get("p_tukey"), 1e-5, 1e-12)),
                                ("difference", num_close(x.get("difference"), y.get("difference"), 1e-5, 1e-9)),
                                ("q", num_close(x.get("q"), y.get("q"), 1e-5, 1e-9)),
                                ("ci95", lists_close(x.get("ci95"), y.get("ci95"), 1e-5, 1e-9)),
                            ]
                            bad = [name for name, passed in checks_pair if not passed]
                            if bad:
                                ok = False
                                detail.append(f"{x.get('pair')}: {bad}")
                        checks.add(f"{qid} posthoc Tukey", "pass" if ok else "fail",
                                   "; ".join(detail)[:2000] or f"recomputed_pairs={len(exp_pairs)} "
                                   f"result_pairs={len(got_pairs)}")
                    else:
                        p_ok = len(exp_pairs) == len(got_pairs) and all(
                            x.get("pair") == y.get("pair") and num_close(x.get("p_holm"), y.get("p_holm"), 1e-5, 1e-12)
                            for x, y in zip(exp_pairs, got_pairs))
                        checks.add(f"{qid} posthoc Holm p", "pass" if p_ok else "fail",
                                   f"recomputed_pairs={len(exp_pairs)} result_pairs={len(got_pairs)}")
                        detail = []
                        value_ok = len(exp_pairs) == len(got_pairs)
                        for x, y in zip(exp_pairs, got_pairs):
                            pair_label = x.get("pair")
                            if pair_label != y.get("pair"):
                                value_ok = False
                                detail.append(f"pair order {pair_label} != {y.get('pair')}")
                            t_key = "student_t" if (
                                method == "anova_oneway" and policy not in ("welch_holm", "welch")
                            ) else "welch_t"
                            tests = [
                                ("p", num_close(x.get("p"), y.get("p"), 1e-5, 1e-12)),
                                ("t", num_close(x.get("t"), y.get(t_key), 1e-5, 1e-9)),
                                ("mean", num_close(x["mean_difference"].get("estimate"),
                                                   (y.get("mean_difference") or {}).get("estimate"), 1e-5, 1e-9)),
                                ("mean_ci", lists_close(x["mean_difference"].get("ci95"),
                                                        (y.get("mean_difference") or {}).get("ci95"), 1e-5, 1e-9)),
                                ("effect", num_close(x["effect_size"].get("value"),
                                                     (y.get("effect_size") or {}).get("value"), 1e-5, 1e-9)),
                                ("effect_ci", lists_close(x["effect_size"].get("ci95"),
                                                          (y.get("effect_size") or {}).get("ci95"), 1e-5, 1e-9)),
                                ("mw_p", num_close(x["mann_whitney"].get("p"),
                                                   (y.get("mann_whitney") or {}).get("p"), 1e-5, 1e-12)),
                                ("mw_u", num_close(x["mann_whitney"].get("U"),
                                                   (y.get("mann_whitney") or {}).get("U"), 1e-5, 1e-9)),
                                ("rb", num_close(x["rank_biserial"].get("value"),
                                                 (y.get("rank_biserial") or {}).get("value"), 1e-5, 1e-9)),
                                ("rb_ci", lists_close(x["rank_biserial"].get("ci95"),
                                                      (y.get("rank_biserial") or {}).get("ci95"), 1e-5, 1e-9)),
                                ("basis", x.get("p_holm_basis") == y.get("p_holm_basis")),
                            ]
                            bad = [name for name, ok in tests if not ok]
                            if bad:
                                value_ok = False
                                detail.append(f"{pair_label}: {bad}")
                        checks.add(f"{qid} posthoc pairwise effects/CIs",
                                   "pass" if value_ok else "fail", "; ".join(detail)[:3000])
        elif qtype == "correlation":
            xcol = resolve_column(q.get("x"), list(derived.columns), aliases)
            ycol = resolve_column(q.get("y"), list(derived.columns), aliases)
            if not xcol or not ycol:
                checks.add(f"{qid} variables resolved", "fail", "x/y not resolvable"); continue
            top_policy = plan.get("duplicate_policy") or (plan.get("clean") or {}).get("duplicate_policy") or "preserve_and_report"
            dup_policy = q.get("duplicate_policy") or top_policy
            qframe = derived.drop_duplicates().reset_index(drop=True) if dup_policy == "exclude_exact_rows" else derived
            work = pd.DataFrame({"x": coerce_num(qframe[xcol]), "y": coerce_num(qframe[ycol])}).dropna()
            xarr = work["x"].to_numpy(dtype=float); yarr = work["y"].to_numpy(dtype=float)
            method = rq.get("method")
            checks.add(f"{qid} method allowed", "pass" if method in CORR_METHODS else "fail", str(method))
            check_method_chain(q, rq, {}, CORR_METHODS, checks, qid)
            checks.add(f"{qid} n pairs", "pass" if len(work) == rq.get("n") else "fail",
                       f"recomputed={len(work)} result={rq.get('n')}")
            if method == "pearson_r":
                exp = vm.pearson(xarr, yarr)
                checks.add(f"{qid} p-value", "pass" if num_close(exp["p"], rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                           f"recomputed={exp['p']} result={rq.get('p_raw')}")
                checks.add(f"{qid} statistic", "pass" if num_close(exp["r"], rq.get("statistic"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['r']} result={rq.get('statistic')}")
                compare_effect(rq.get("effect_size") or {}, {"name": "Pearson r", "value": exp["r"], "ci95": exp["ci95"]}, checks, qid)
                independent_p[qid] = exp["p"]
            elif method == "spearman_rho":
                exp = vm.spearman(xarr, yarr, seed)
                checks.add(f"{qid} p-value", "pass" if num_close(exp["p"], rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                           f"recomputed={exp['p']} result={rq.get('p_raw')}")
                checks.add(f"{qid} statistic", "pass" if num_close(exp["rho"], rq.get("statistic"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['rho']} result={rq.get('statistic')}")
                compare_effect(rq.get("effect_size") or {}, {"name": "Spearman rho", "value": exp["rho"], "ci95": exp["ci95"]}, checks, qid)
                independent_p[qid] = exp["p"]
        elif qtype == "paired":
            xcol = resolve_column(q.get("x"), list(derived.columns), aliases)
            ycol = resolve_column(q.get("y"), list(derived.columns), aliases)
            if not xcol or not ycol:
                checks.add(f"{qid} variables resolved", "fail", "x/y not resolvable"); continue
            top_policy = plan.get("duplicate_policy") or (plan.get("clean") or {}).get("duplicate_policy") or "preserve_and_report"
            dup_policy = q.get("duplicate_policy") or top_policy
            qframe = derived.drop_duplicates().reset_index(drop=True) if dup_policy == "exclude_exact_rows" else derived
            work = pd.DataFrame({"x": coerce_num(qframe[xcol]), "y": coerce_num(qframe[ycol])}).dropna()
            xarr = work["x"].to_numpy(dtype=float); yarr = work["y"].to_numpy(dtype=float)
            method = rq.get("method")
            checks.add(f"{qid} method allowed", "pass" if method in PAIRED_METHODS else "fail", str(method))
            rule = q.get("normality_rule") or plan.get("normality_rule") or "clt_n30"
            flags = flags_for_paired(xarr, yarr, rule)
            check_method_chain(q, rq, flags, PAIRED_METHODS, checks, qid)
            checks.add(f"{qid} n pairs", "pass" if len(work) == rq.get("n_pairs") else "fail",
                       f"recomputed={len(work)} result={rq.get('n_pairs')}")
            if method == "paired_t":
                exp = vm.paired_ttest(xarr, yarr)
                checks.add(f"{qid} p-value", "pass" if num_close(exp["p"], rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                           f"recomputed={exp['p']} result={rq.get('p_raw')}")
                checks.add(f"{qid} statistic", "pass" if num_close(exp["t"], rq.get("statistic"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['t']} result={rq.get('statistic')}")
                compare_effect(rq.get("effect_size") or {}, {"name": "Cohen's d_z (paired)", "value": exp["dz"], "ci95": exp["dz_ci95"]}, checks, qid)
                independent_p[qid] = exp["p"]
            elif method == "wilcoxon_signed_rank":
                exp = vm.paired_wilcoxon(xarr, yarr, seed)
                checks.add(f"{qid} p-value", "pass" if num_close(exp["p"], rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                           f"recomputed={exp['p']} result={rq.get('p_raw')}")
                checks.add(f"{qid} statistic", "pass" if num_close(exp["statistic"], rq.get("statistic"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['statistic']} result={rq.get('statistic')}")
                compare_effect(rq.get("effect_size") or {}, {"name": "matched-pairs rank-biserial r", "value": exp["rank_biserial"], "ci95": exp["rank_biserial_ci95"]}, checks, qid)
                independent_p[qid] = exp["p"]
        elif qtype == "categorical_association":
            xcol = resolve_column(q.get("x") or q.get("outcome"), list(derived.columns), aliases)
            ycol = resolve_column(q.get("y") or q.get("group"), list(derived.columns), aliases)
            if not xcol or not ycol:
                checks.add(f"{qid} variables resolved", "fail", "x/y not resolvable"); continue
            work = derived[[xcol, ycol]].dropna().astype(str)
            lx = natural_labels(list(pd.unique(work[xcol]))); ly = natural_labels(list(pd.unique(work[ycol])))
            table = pd.crosstab(work[ycol], work[xcol]).reindex(index=ly, columns=lx, fill_value=0).to_numpy()
            method = rq.get("method")
            checks.add(f"{qid} method allowed", "pass" if method in CAT_METHODS else "fail", str(method))
            flags = flags_for_categorical(table)
            check_method_chain(q, rq, flags, CAT_METHODS, checks, qid)
            if method == "chi_square":
                exp = vm.chi_square(table)
                checks.add(f"{qid} p-value", "pass" if num_close(exp["p"], rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                           f"recomputed={exp['p']} result={rq.get('p_raw')}")
                checks.add(f"{qid} statistic", "pass" if num_close(exp["chi2"], rq.get("statistic"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['chi2']} result={rq.get('statistic')}")
                exp_eff = {"name": "Cramer's V", "value": vm.cramers_v(table), "ci95": vm.cramers_v_ci(table, seed)}
                compare_effect(rq.get("effect_size") or {}, exp_eff, checks, qid)
                independent_p[qid] = exp["p"]
            elif method == "fisher_exact":
                exp = vm.fisher(table)
                checks.add(f"{qid} p-value", "pass" if num_close(exp["p"], rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                           f"recomputed={exp['p']} result={rq.get('p_raw')}")
                checks.add(f"{qid} statistic", "pass" if num_close(exp["odds_ratio"], rq.get("statistic"), 1e-5, 1e-9) else "fail",
                           f"recomputed={exp['odds_ratio']} result={rq.get('statistic')}")
                compare_effect(rq.get("effect_size") or {}, {"name": "odds ratio", "value": exp["odds_ratio"], "ci95": exp["or_ci95"]}, checks, qid)
                independent_p[qid] = exp["p"]
        elif qtype == "descriptive":
            checks.add(f"{qid} descriptive-only", "pass" if rq.get("method") == "descriptive_only" else "fail",
                       f"method={rq.get('method')}")
        else:
            checks.add(f"{qid} question type supported", "fail", f"unknown type {qtype}")
    # Top-level multiplicity adjustment.
    top_multi = str(plan.get("multiple_comparison") or plan.get("multiplicity") or "none").lower()
    if independent_p:
        if top_multi in ("holm", "bh"):
            ordered_ids = [str(r.get("id")) for r in result_questions if str(r.get("id")) in independent_p]
            pvals = [independent_p[qid] for qid in ordered_ids]
            adjusted = vm.holm(pvals) if top_multi == "holm" else vm.bh(pvals)
            adj_by_id = dict(zip(ordered_ids, adjusted))
            for rq in result_questions:
                qid = str(rq.get("id"))
                if qid in adj_by_id:
                    val = rq.get("p_adjusted")
                    checks.add(f"{qid} multiplicity adjustment", "pass" if num_close(val, adj_by_id[qid], 1e-5, 1e-12) else "fail",
                               f"recomputed={adj_by_id[qid]} result={val}")
        else:
            for rq in result_questions:
                if rq.get("p_raw") is not None:
                    checks.add(f"{rq.get('id')} p_adjusted equals raw", "pass" if num_close(rq.get("p_adjusted"), rq.get("p_raw"), 1e-5, 1e-12) else "fail",
                               f"raw={rq.get('p_raw')} adjusted={rq.get('p_adjusted')}")
    # Artifacts, outputs, report, verification status
    def artifact_ok():
        output = result.get("outputs") or {}
        bad = []
        for key, value in output.items():
            if key == "verification" or value == "verification.json":
                continue
            if not isinstance(value, str) or not (output_dir / value).is_file():
                bad.append(f"{key}:{value}")
        return bad
    bad_artifacts = artifact_ok()
    checks.add("output artifacts exist", "pass" if not bad_artifacts else "fail", str(bad_artifacts[:20]))
    report_path = output_dir / "report.md"
    if report_path.is_file():
        report_text = report_path.read_text(encoding="utf-8")
        missing_conclusions = []
        for rq in result_questions:
            if rq.get("status") == "ok" and rq.get("conclusion"):
                if rq["conclusion"] not in report_text:
                    missing_conclusions.append(rq.get("id"))
        checks.add("report conclusions present", "pass" if not missing_conclusions else "fail",
                   f"missing={missing_conclusions}")
        checks.add("report exists", "pass", f"{len(report_text)} chars")
    else:
        checks.add("report exists", "fail", "report.md not found")
    if result.get("verification_status") in ("passed", "failed", "unverified"):
        checks.add("prior verification recorded", "pass", str(result.get("verification_status")))
    # Final predicted status type
    if contract:
        status_detail = result.get("status_detail") or {}
        final_verification = "failed" if any(c["status"] == "fail" for c in checks.items) else (
            "unverified" if any(c["status"] == "unverified" for c in checks.items) else "passed")
        provisional = dict(result)
        provisional["status_detail"] = {**status_detail, "verification": final_verification}
        final_status = cr.choose_status(provisional, contract, final_verification)
        status_spec = (fields_spec.get("status") or {})
        if "status" in required:
            checks.add("final contract status type", "pass" if cr.type_ok(final_status, status_spec) else "fail",
                       f"final_status={final_status!r} spec={status_spec}")
    return 0, result, checks.items


def field_in_result(result: dict[str, Any], field: str) -> bool:
    return field in result


def _accepts_null_verify(spec: dict[str, Any]) -> bool:
    typ = spec.get("type")
    return typ == "null" or (isinstance(typ, list) and "null" in typ)


def _validate_contract_nested(value: Any, spec: dict[str, Any], path: str,
                              missing: list[str], type_issues: list[str], depth: int = 0) -> None:
    if depth > 8:
        return
    typ = spec.get("type")
    if isinstance(typ, list):
        type_names = {str(t) for t in typ}
    else:
        type_names = {str(typ)} if isinstance(typ, str) else set()
    if (typ == "object" or "object" in type_names or isinstance(spec.get("properties"), dict)):
        if not isinstance(value, dict):
            type_issues.append(f"{path}: expected object, got {type(value).__name__}")
            return
        props = spec.get("properties") or {}
        required = [str(x) for x in (spec.get("required") or [])]
        for name in required:
            if name not in value:
                missing.append(f"{path}.{name}")
            elif value.get(name) is None and not _accepts_null_verify(props.get(name) or {}):
                missing.append(f"{path}.{name}")
        for name, subspec in props.items():
            if name in value and value.get(name) is not None:
                _validate_contract_nested(value.get(name), subspec, f"{path}.{name}", missing, type_issues, depth + 1)
            elif name in value and value.get(name) is None and not _accepts_null_verify(subspec):
                # required nulls are reported above; an optional non-null field
                # explicitly set to null is a type problem only if not allowed.
                if name in required:
                    pass
                else:
                    type_issues.append(f"{path}.{name}: null not allowed by {subspec}")
        return
    if typ == "array" or "array" in type_names or isinstance(spec.get("items"), dict):
        if not isinstance(value, list):
            type_issues.append(f"{path}: expected array, got {type(value).__name__}")
            return
        item_spec = spec.get("items") or {}
        for index, item in enumerate(value):
            _validate_contract_nested(item, item_spec, f"{path}[{index}]", missing, type_issues, depth + 1)
        return
    if not cr.type_ok(value, spec):
        type_issues.append(f"{path}: type={type(value).__name__} spec={spec}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--update-result", action="store_true", default=True)
    parser.add_argument("--no-update-result", dest="update_result", action="store_false")
    args = parser.parse_args(argv)
    work = Path(args.work); out = Path(args.output)
    _rc, result, checks = verify_result(work, out)
    failed = any(c["status"] == "fail" for c in checks)
    unverified = any(c["status"] == "unverified" for c in checks)
    status = "failed" if failed else ("unverified" if unverified else "passed")
    verification = {
        "status": status,
        "verifier": "verify_output.py (v5 independent verifier)",
        "checked_at": time.time(),
        "summary": {"total": len(checks),
                    "pass": sum(1 for c in checks if c["status"] == "pass"),
                    "fail": sum(1 for c in checks if c["status"] == "fail"),
                    "unverified": sum(1 for c in checks if c["status"] == "unverified")},
        "checks": json_finite(checks),
    }
    if result is None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "verification.json").write_text(json.dumps(json_finite(verification), ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                               encoding="utf-8")
        print(json.dumps({"status": status, "summary": verification["summary"]}, ensure_ascii=False))
        return 1 if failed else 2
    # Update result.json with the final verification/status fields.
    if args.update_result:
        result = dict(result)
        result["verification"] = verification
        result["verification_status"] = status
        sd = dict(result.get("status_detail") or {})
        sd["verification"] = status
        result["status_detail"] = sd
        # Contract-aware overall status.
        contract = {}
        try:
            boot = json.loads((work / "bootstrap.json").read_text(encoding="utf-8"))
            contract = boot.get("contract") or {}
        except Exception:
            pass
        result["status"] = cr.choose_status(result, contract, status)
        cr_report = result.get("contract_report")
        if isinstance(cr_report, dict):
            cr_report["status_value"] = result["status"]
            cr_report["verification_status"] = status
        result["contract_report"] = cr_report
        # Keep aliased contract fields (e.g. 状态/验证) synchronized with the
        # final root truth after verification.
        cr.refresh_contract_aliases(result, contract)
        (out / "result.json").write_text(json.dumps(json_finite(result), ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                         encoding="utf-8")
    (out / "verification.json").write_text(json.dumps(json_finite(verification), ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                           encoding="utf-8")
    summary = {"status": status, "summary": verification["summary"], "result_updated": bool(args.update_result)}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if status == "passed" else (1 if status == "failed" else 2)


if __name__ == "__main__":
    raise SystemExit(main())
