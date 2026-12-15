"""Cleaning: type coercion, NA tokens, duplicates, missing-value accounting, outlier flags.

Every step returns counts and affected rows, so a reviewer can recompute each decision
from the original file. Nothing is imputed and nothing is removed silently.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

NA_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nil", "missing", "?", "-", "--", ".",
    "空", "缺失", "无", "#n/a", "n.a.", "not available", "not measured",
}

NUMERIC_HINTS = re.compile(
    r"(value|meas|score|count|num|rate|ratio|percent|pct|conc|level|amount|length|"
    r"width|height|weight|mass|temp|pressure|time|age|dose|strength|yield|growth|"
    r"survival|expression|intensity|absorbance|density|area|volume|speed|velocity|"
    r"距离|长度|温度|压力|浓度|含量|剂量|时间|年龄|强度|速率|比例)", re.IGNORECASE,
)


def strip_units(text: str, with_meta: bool = False):
    """Turn a possibly unit-bearing numeric string into a float.

    Returns (value, had_unit). Accepts thousands separators, percent, unicode minus
    and a trailing unit token such as mg/L or µg.
    """
    if text is None:
        return (None, False, False) if with_meta else (None, False)
    original = str(text).strip()
    if original == "":
        return (None, False, False) if with_meta else (None, False)
    token = original.replace("\u2212", "-").replace("−", "-").replace("，", ",")
    had_unit = False
    # percent -> proportion is NOT applied silently; the value is returned as written.
    percent = token.endswith("%")
    if percent:
        token = token[:-1].strip()
        had_unit = True
    token = re.sub(r"[,\s](?=\d{3}\b)", "", token)
    match = re.match(
        r"^([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*[A-Za-zμµΩ°%/·\^0-9\-]*$", token
    )
    if match:
        try:
            value = float(match.group(1))
        except ValueError:
            return (None, had_unit, False) if with_meta else (None, had_unit)
        if percent:
            value = value / 100.0
            had_unit = True
        else:
            if token != match.group(1).strip():
                had_unit = True
        return (value, had_unit, percent) if with_meta else (value, had_unit)
    try:
        value = float(token)
        return (value, had_unit, percent) if with_meta else (value, had_unit)
    except ValueError:
        return (None, had_unit, False) if with_meta else (None, had_unit)


def normalize_na(frame: pd.DataFrame,
                 extra_tokens: Any = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Replace NA-like tokens. ``extra_tokens`` may be a list (all columns) or a
    {column: [tokens]} mapping supplied by the case data dictionary."""
    frame = frame.copy()
    frame.columns = [str(c).strip() for c in frame.columns]
    replaced: dict[str, int] = {}
    global_tokens = set()
    column_tokens: dict[str, set[str]] = {}
    if isinstance(extra_tokens, dict):
        for column, tokens in extra_tokens.items():
            values = tokens if isinstance(tokens, (list, tuple, set)) else [tokens]
            cleaned = {str(t).strip().lower() for t in values if str(t).strip()}
            if str(column) == "__all__":
                global_tokens |= cleaned
            else:
                column_tokens[str(column)] = cleaned
    elif isinstance(extra_tokens, (list, tuple, set)):
        global_tokens = {str(t).strip().lower() for t in extra_tokens if str(t).strip()}
    for column in frame.columns:
        series = frame[column]
        tokens = set(NA_TOKENS) | global_tokens | column_tokens.get(str(column), set())
        if series.dtype == object or str(series.dtype) in {"string", "str"}:
            stripped = series.astype("string").str.strip()
            mask = stripped.str.lower().isin(tokens)
            if mask.any():
                replaced[str(column)] = int(mask.sum())
                frame.loc[mask, column] = np.nan
            frame[column] = frame[column].replace({"": np.nan})
        elif pd.api.types.is_numeric_dtype(series):
            numeric_tokens = []
            for token in tokens:
                try:
                    numeric_tokens.append(float(token))
                except (TypeError, ValueError):
                    continue
            if numeric_tokens:
                mask = series.isin(numeric_tokens)
                if bool(mask.any()):
                    replaced[str(column)] = int(mask.sum())
                    frame.loc[mask, column] = np.nan
    return frame, {"na_tokens_replaced": replaced}


def coerce_columns(frame: pd.DataFrame, force_numeric: list[str] | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    frame = frame.copy()
    log: dict[str, Any] = {"coerced_numeric": [], "coercion_failures": {}, "unit_stripped": {},
                           "kept_categorical": [], "unrecognized_columns": [],
                           "percent_to_proportion": {}, "scale_changes": []}
    force_numeric = force_numeric or []
    for column in frame.columns:
        series = frame[column]
        if pd.api.types.is_numeric_dtype(series):
            continue
        if pd.api.types.is_bool_dtype(series):
            continue
        non_null = series.dropna()
        if len(non_null) == 0:
            log["unrecognized_columns"].append(str(column))
            continue
        samples = non_null.astype(str).head(200)
        numeric_like = samples.map(lambda s: strip_units(s)[0] is not None)
        ratio = float(numeric_like.mean())
        hinted = bool(NUMERIC_HINTS.search(str(column))) or str(column) in force_numeric
        if ratio >= 0.95 or (hinted and ratio >= 0.6):
            meta = series.map(lambda s: strip_units(s, with_meta=True) if pd.notna(s) else (np.nan, False, False))
            converted = meta.map(lambda item: item[0])
            percent_mask = meta.map(lambda item: bool(item[2]))
            percent_count = int(percent_mask.sum())
            if percent_count:
                log["percent_to_proportion"][str(column)] = percent_count
                log["scale_changes"].append({
                    "column": str(column),
                    "from": "percent string (e.g. '25%')",
                    "to": "proportion (0.25)",
                    "count": percent_count,
                    "note": "the unit label (%) no longer applies to the converted value; "
                            "descriptive statistics and figures use the proportion scale",
                })
            failure_mask = pd.notna(series) & converted.isna()
            failures = int(failure_mask.sum())
            if failures:
                log["coercion_failures"][str(column)] = {
                    "count": failures,
                    "samples": [str(v) for v in series[failure_mask].head(5).tolist()],
                }
            unit_hits = series.map(lambda s: strip_units(s)[1] if pd.notna(s) else False)
            if bool(unit_hits.any()):
                log["unit_stripped"][str(column)] = int(unit_hits.sum())
            frame[column] = pd.to_numeric(converted, errors="coerce")
            log["coerced_numeric"].append(str(column))
        else:
            log["kept_categorical"].append(str(column))
            frame[column] = series.astype("string").str.strip()
    return frame, log


def duplicate_id_report(frame: pd.DataFrame, id_columns: list[str]) -> dict[str, Any]:
    """Rows sharing an identifier that is expected to be unique (not the same as identical rows)."""
    report: dict[str, Any] = {}
    for column in id_columns:
        if column not in frame.columns:
            continue
        values = frame[column].dropna()
        duplicates = int(values.duplicated().sum())
        if duplicates:
            report[str(column)] = {
                "rows_with_repeated_id": duplicates,
                "unique_ids": int(values.nunique()),
                "note": "same identifier appears in several rows; decide whether these are true "
                        "repeated measurements or a duplicated import before treating them as duplicates",
            }
    return report


def remove_duplicates(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    before = len(frame)
    duplicate_mask = frame.duplicated(keep="first")
    duplicates = int(duplicate_mask.sum())
    kept = frame.loc[~duplicate_mask].reset_index(drop=True)
    info: dict[str, Any] = {
        "rows_before": int(before),
        "rows_after": int(len(kept)),
        "exact_duplicates_removed": duplicates,
        "sample_duplicate_positions": [int(i) for i in np.flatnonzero(duplicate_mask)[:10]],
        "rule": "exact duplicate rows (all columns equal) removed, first occurrence kept",
    }
    return kept, info


def missing_report(frame: pd.DataFrame) -> dict[str, Any]:
    total = len(frame)
    per_column = {str(c): int(frame[c].isna().sum()) for c in frame.columns}
    rows_incomplete = int(frame.isna().any(axis=1).sum()) if len(frame) else 0
    return {
        "rows": int(total),
        "rows_with_any_missing": rows_incomplete,
        "per_column": per_column,
        "per_column_rate": {k: (round(v / total, 6) if total else None) for k, v in per_column.items()},
    }


def drop_incomplete(frame: pd.DataFrame, columns: list[str]) -> tuple[pd.DataFrame, dict[str, Any]]:
    columns = [c for c in columns if c in frame.columns]
    before = len(frame)
    if not columns or before == 0:
        return frame, {"rule": "listwise deletion", "columns": columns, "rows_before": before,
                       "rows_after": before, "rows_removed": 0}
    mask = frame[columns].isna().any(axis=1)
    kept = frame.loc[~mask].reset_index(drop=True)
    removed = int(mask.sum())
    return kept, {
        "rule": "listwise deletion (no imputation)",
        "columns": columns,
        "rows_before": int(before),
        "rows_after": int(len(kept)),
        "rows_removed": removed,
        "per_column_missing_in_dropped_set": {
            str(c): int(frame.loc[mask, c].isna().sum()) for c in columns
        },
    }


def flag_outliers(frame: pd.DataFrame, numeric_columns: list[str]) -> tuple[pd.DataFrame, dict[str, Any]]:
    frame = frame.copy()
    report: dict[str, Any] = {"rule": "IQR 1.5x and MAD robust z |z|>3.5; values are flagged, not removed",
                              "flag_semantics": {
                                  "iqr_outliers": "single-rule flag (IQR 1.5x)",
                                  "mad_outliers": "single-rule flag (MAD robust z, |z|>3.5)",
                                  "both_flags": "consensus flag: both rules agree",
                              },
                              "columns": {}}
    for column in numeric_columns:
        if column not in frame.columns:
            continue
        series = pd.to_numeric(frame[column], errors="coerce").astype(float)
        valid = series.dropna()
        if len(valid) < 4:
            report["columns"][str(column)] = {"status": "skipped", "reason": "fewer than 4 values"}
            continue
        q1, q3 = valid.quantile(0.25), valid.quantile(0.75)
        iqr = float(q3 - q1)
        low, high = float(q1 - 1.5 * iqr), float(q3 + 1.5 * iqr)
        iqr_mask = (series < low) | (series > high)
        median = float(valid.median())
        mad = float((valid - median).abs().median())
        if mad > 0:
            robust_z = 0.6745 * (series - median) / mad
            mad_mask = robust_z.abs() > 3.5
        else:
            robust_z = pd.Series(np.nan, index=series.index)
            mad_mask = pd.Series(False, index=series.index)
        flag_column = f"__outlier_{column}"
        frame[flag_column] = (iqr_mask & mad_mask)
        frame[f"__outlier_iqr_{column}"] = iqr_mask
        frame[f"__outlier_mad_{column}"] = mad_mask
        report["columns"][str(column)] = {
            "n_used": int(len(valid)),
            "q1": float(q1), "q3": float(q3), "iqr": iqr,
            "lower_fence": low, "upper_fence": high, "median": median, "mad": mad,
            "iqr_outliers": int(iqr_mask.sum()),
            "mad_outliers": int(mad_mask.sum()),
            "both_flags": int((iqr_mask & mad_mask).sum()),
            "sample_outlier_values": [float(v) for v in series[mad_mask].dropna().head(10).tolist()],
        }
        if iqr == 0:
            report["columns"][str(column)]["note"] = "IQR is zero; flags rely on the MAD rule only"
    return frame, report


def sensitivity_table(frame: pd.DataFrame, target: str, group: str) -> dict[str, Any]:
    """Compare group means with and without flagged outliers (sensitivity, not a decision)."""
    flag = f"__outlier_{target}"
    if flag not in frame.columns or group not in frame.columns:
        return {"status": "unavailable"}
    valid = frame[[target, group, flag]].dropna(subset=[target, group])
    if valid.empty:
        return {"status": "no_rows"}
    kept = valid.loc[~valid[flag].astype(bool)]
    rows: dict[str, Any] = {}
    for level, chunk in valid.groupby(group, dropna=True):
        kept_chunk = kept.loc[kept[group] == level][target]
        rows[str(level)] = {
            "n_all": int(chunk[target].notna().sum()),
            "mean_all": float(chunk[target].mean()),
            "n_without_flagged": int(len(kept_chunk)),
            "mean_without_flagged": float(kept_chunk.mean()) if len(kept_chunk) else None,
        }
    return {"status": "ok", "flagged_rows": int(valid[flag].astype(bool).sum()), "per_group": rows}
