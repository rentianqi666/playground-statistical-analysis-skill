#!/usr/bin/env python3
"""v5 input adaptation and case/contract bootstrap.

This module is deliberately independent from the legacy v4 analyzer. It only
uses the public case/task inputs, never network or prepared answers.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SCHEMA_VERSION = "5.0"
DATA_EXTS = (".csv", ".tsv", ".txt", ".data", ".xls", ".xlsx", ".json", ".parquet",
             ".db", ".sqlite", ".sqlite3")
NA_VALUES = {
    "", "na", "n/a", "n.a.", "nan", "null", "none", "nil", "missing", "?",
    "-", "--", ".", "空", "缺失", "无", "#n/a", "not available", "not measured",
}
SQLITE_NON_DATA_RE = re.compile(
    r"(^|_)(notes?|readme|read_me|metadata|meta|provenance|source|dictionary|codebook|schema|audit|log|logs|manifest)($|_)",
    re.I,
)
NON_DATA_FILE_RE = re.compile(
    r"(task|readme|read_me|notes?|dictionary|codebook|contract|rubric|instruction|requirement|manifest|provenance|metadata)",
    re.I,
)
EXACT_NON_DATA_NAMES = {
    "case.json", "task.md", "task.txt", "readme.md", "readme.txt",
    "output_contract.json", "output_contract.md", "output_contract.txt",
    "contract.json", "contract.md", "data_dictionary.md", "dictionary.md",
    "requirements.txt", "environment.yaml", "environment.yml",
}


def is_non_data_name(name: str) -> bool:
    low = Path(str(name)).name.lower()
    if low in EXACT_NON_DATA_NAMES:
        return True
    if low.endswith((".md", ".yaml", ".yml")):
        return True
    if low in {"case", "task", "readme", "dictionary", "codebook", "contract", "notes"}:
        return True
    return bool(NON_DATA_FILE_RE.search(low))

IRIS_NAMES = ["sepal_length", "sepal_width", "petal_length", "petal_width", "species"]
WINE_NAMES = ["class", "alcohol", "malic_acid", "ash", "alcalinity_of_ash", "magnesium",
              "total_phenols", "flavanoids", "nonflavanoid_phenols", "proanthocyanins",
              "color_intensity", "hue", "od280_od315_of_diluted_wines", "proline"]
CONCRETE_NAMES = ["cement", "blast_furnace_slag", "fly_ash", "water", "superplasticizer",
                  "coarse_aggregate", "fine_aggregate", "age", "compressive_strength"]

KNOWN_ALIASES = {
    "iris": {
        "sepal_length": ["sepal_length", "sepallength", "sepal length", "sepal length (cm)", "sepallengthcm"],
        "sepal_width": ["sepal_width", "sepalwidth", "sepal width", "sepal width (cm)", "sepalwidthcm"],
        "petal_length": ["petal_length", "petallength", "petal length", "petal length (cm)", "petallengthcm"],
        "petal_width": ["petal_width", "petalwidth", "petal width", "petal width (cm)", "petalwidthcm"],
        "species": ["species", "class", "variety", "iris species"],
    },
    "wine": {
        "class": ["class", "class_id", "wine class", "cultivar"],
        "alcohol": ["alcohol"],
        "malic_acid": ["malic_acid", "malic acid"],
        "ash": ["ash"],
        "alcalinity_of_ash": ["alcalinity_of_ash", "alcalinity of ash", "alkalinity of ash", "alkalinity_of_ash"],
        "magnesium": ["magnesium"],
        "total_phenols": ["total_phenols", "total phenols"],
        "flavanoids": ["flavanoids", "flavonoids"],
        "nonflavanoid_phenols": ["nonflavanoid_phenols", "nonflavanoid phenols", "non-flavanoid phenols"],
        "proanthocyanins": ["proanthocyanins"],
        "color_intensity": ["color_intensity", "color intensity", "colour intensity"],
        "hue": ["hue"],
        "od280_od315_of_diluted_wines": ["od280_od315_of_diluted_wines", "od280/od315 of diluted wines",
                                          "od280 od315 of diluted wines", "od280/od315"],
        "proline": ["proline"],
    },
    "concrete": {
        "cement": ["cement", "cement (component 1)(kg in a m^3 mixture)", "cement component 1"],
        "blast_furnace_slag": ["blast_furnace_slag", "blast furnace slag", "blast furnace slag (component 2)",
                               "blast furnace slag component 2"],
        "fly_ash": ["fly_ash", "fly ash", "fly ash (component 3)"],
        "water": ["water", "water (component 4)"],
        "superplasticizer": ["superplasticizer", "superplasticizer (component 5)", "super plasticizer"],
        "coarse_aggregate": ["coarse_aggregate", "coarse aggregate", "coarse aggregate (component 6)"],
        "fine_aggregate": ["fine_aggregate", "fine aggregate", "fine aggregate (component 7)"],
        "age": ["age", "age (day)", "age (days)"],
        "compressive_strength": ["compressive_strength", "concrete compressive strength",
                                  "concrete compressive strength(mpa)", "concrete compressive strength (mpa)",
                                  "strength"],
    },
}


def norm_key(value: Any) -> str:
    text = str(value).strip().lower()
    text = text.replace("μ", "u").replace("µ", "u")
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", text)
    return re.sub(r"_+", "_", text).strip("_")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path: str, limit: int = 2_000_000) -> str:
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030", "latin-1"):
        try:
            return data.decode(enc)[:limit]
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")[:limit]


def load_json(path: str) -> Any:
    return json.loads(read_text(path))


def _swallow_error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def is_numeric_token(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (int, float, np.number)) and not isinstance(value, bool):
        return math.isfinite(float(value))
    text = str(value).strip()
    if text.lower() in NA_VALUES:
        return False
    try:
        float(text.replace("%", ""))
        return True
    except ValueError:
        return False


def normalize_missing(frame: pd.DataFrame, extra_tokens: Any = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Replace explicit missing tokens without imputation or row deletion.

    extra_tokens are codes declared by the case/data dictionary (e.g. -99). They
    are applied only when explicitly declared; values are never guessed from
    the magnitude of the data.
    """
    out = frame.copy()
    counts: dict[str, int] = {}
    extra_text: set[str] = set()
    extra_numeric: set[float] = set()
    if extra_tokens is not None:
        token_iter = extra_tokens if isinstance(extra_tokens, (list, tuple, set)) else [extra_tokens]
        for token in token_iter:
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
        series = out[col]
        replaced = 0
        if pd.api.types.is_numeric_dtype(series):
            converted = pd.to_numeric(series, errors="coerce")
            if extra_numeric:
                converted = converted.mask(converted.isin(extra_numeric))
            out[col] = converted
            replaced = int(converted.isna().sum())
        else:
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
            out[col] = series.map(clean_one)
            replaced = int(out[col].isna().sum())
        if replaced:
            counts[str(col)] = replaced
    return out, {"na_tokens_replaced": counts,
                 "extra_missing_codes": sorted(extra_text)}


def infer_column_types(frame: pd.DataFrame) -> list[dict[str, Any]]:
    columns = []
    for col in frame.columns:
        series = frame[col]
        nonnull = series.dropna()
        numeric = 0
        if len(nonnull):
            numeric = int(nonnull.map(is_numeric_token).sum())
            ratio = numeric / len(nonnull)
        else:
            ratio = 0.0
        uniques = list(pd.unique(nonnull.astype(str)))[:20]
        columns.append({
            "name": str(col),
            "inferred_type": "numeric" if ratio >= 0.9 else ("mixed" if numeric else "text"),
            "numeric_ratio": round(ratio, 4),
            "n_unique": int(series.nunique(dropna=True)),
            "n_missing": int(series.isna().sum()),
            "low_cardinality": bool(1 < series.nunique(dropna=True) <= 30),
            "sample_values": uniques[:8],
        })
    return columns


def try_numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def detect_dataset(rows: list[list[str]], filename: str = "") -> dict[str, Any] | None:
    """Recognize the public UCI snapshots for provenance and column naming only.

    This never supplies answer values or gates inference. The structure check is
    intentionally strict; if it does not match, neutral column names are used.
    """
    if not rows:
        return None
    n_rows = len(rows)
    n_cols = max(len(r) for r in rows)
    if n_rows == 0 or n_cols < 2:
        return None
    nonempty = [[str(v).strip() if v is not None else "" for v in r] for r in rows]
    first = nonempty[0]

    def col_numeric(idx: int) -> float:
        vals = [r[idx] for r in nonempty if idx < len(r)]
        vals = [v for v in vals if v not in ("", "nan", "None")]
        if not vals:
            return 0.0
        return sum(1 for v in vals if is_numeric_token(v)) / len(vals)

    base = os.path.basename(filename).lower()
    if n_rows == 150 and n_cols == 5:
        species_vals = {str(r[4]).strip().lower() for r in nonempty[:150] if len(r) > 4}
        if all(col_numeric(i) >= 0.95 for i in range(4)) and species_vals and all(
            any(key in s for key in ("setosa", "versicolor", "virginica")) for s in species_vals
        ):
            variant = "bezdek" if "bezdek" in base else ("uci_iris" if "iris" in base else "iris_family")
            return {"family": "iris", "variant": variant, "n_rows": n_rows, "n_cols": n_cols,
                    "canonical_names": IRIS_NAMES,
                    "evidence": {"n_rows": 150, "n_cols": 5, "species_labels": sorted(species_vals)[:5]}}
    # A header row may be included; detect 150 data rows from a 151-row file.
    if n_rows == 151 and n_cols == 5 and all(col_numeric(i) >= 0.95 for i in range(4)):
        species_vals = {str(r[4]).strip().lower() for r in nonempty[1:] if len(r) > 4}
        if species_vals and all(any(key in s for key in ("setosa", "versicolor", "virginica")) for s in species_vals):
            return {"family": "iris", "variant": "bezdek" if "bezdek" in base else "iris_family",
                    "n_rows": 150, "n_cols": 5, "header_row_present": True,
                    "canonical_names": IRIS_NAMES,
                    "evidence": {"n_rows": 150, "n_cols": 5, "species_labels": sorted(species_vals)[:5]}}
    if n_rows == 178 and n_cols == 14:
        cls = {str(r[0]).strip() for r in nonempty}
        if cls and cls <= {"1", "2", "3"} and all(col_numeric(i) >= 0.95 for i in range(1, 14)):
            return {"family": "wine", "variant": "uci_wine", "n_rows": n_rows, "n_cols": n_cols,
                    "canonical_names": WINE_NAMES,
                    "evidence": {"n_rows": 178, "n_cols": 14, "class_values": sorted(cls)}}
    if n_rows == 179 and n_cols == 14 and all(col_numeric(i) >= 0.95 for i in range(1, 14)):
        cls = {str(r[0]).strip() for r in nonempty[1:]}
        if cls and cls <= {"1", "2", "3"}:
            return {"family": "wine", "variant": "uci_wine", "n_rows": 178, "n_cols": 14,
                    "header_row_present": True, "canonical_names": WINE_NAMES,
                    "evidence": {"n_rows": 178, "n_cols": 14, "class_values": sorted(cls)}}
    if n_rows == 1030 and n_cols == 9 and all(col_numeric(i) >= 0.95 for i in range(9)):
        return {"family": "concrete", "variant": "uci_concrete", "n_rows": n_rows, "n_cols": n_cols,
                "canonical_names": CONCRETE_NAMES,
                "evidence": {"n_rows": 1030, "n_cols": 9, "all_numeric": True}}
    if n_rows == 1031 and n_cols == 9 and all(col_numeric(i) >= 0.95 for i in range(9)):
        return {"family": "concrete", "variant": "uci_concrete", "n_rows": 1030, "n_cols": 9,
                "header_row_present": True, "canonical_names": CONCRETE_NAMES,
                "evidence": {"n_rows": 1030, "n_cols": 9, "all_numeric": True}}
    return None


def _find_alias(name: str, family: str | None) -> tuple[str | None, str | None]:
    if family not in KNOWN_ALIASES:
        return None, None
    nk = norm_key(name)
    for canonical, aliases in KNOWN_ALIASES[family].items():
        for alias in aliases:
            if nk == norm_key(alias) or nk in norm_key(alias) or norm_key(alias) in nk:
                return canonical, alias
    return None, None


def _unique_names(names: list[str], fallback_prefix: str = "column") -> list[str]:
    out: list[str] = []
    used: set[str] = set()
    for idx, name in enumerate(names, 1):
        base = str(name).strip() if name is not None else ""
        if not base:
            base = f"{fallback_prefix}_{idx}"
        candidate = base
        n = 2
        while candidate in used:
            candidate = f"{base}_{n}"
            n += 1
        used.add(candidate)
        out.append(candidate)
    return out


def detect_delimiter(lines: list[str], ext: str) -> str:
    if ext == ".tsv":
        return "\t"
    sample = "\n".join(lines[:20])
    candidates = [",", "\t", ";", "|"]
    if ext in (".csv", ".txt", ".data"):
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters="".join(candidates))
            return dialect.delimiter
        except Exception:
            pass
    for delim in candidates:
        if sample.count(delim) >= max(1, len(lines[:20]) // 2):
            return delim
    return "" if ext in (".data", ".txt") else ","


def _read_delimited_rows(path: str, ext: str) -> tuple[list[list[str]], dict[str, Any]]:
    raw = Path(path).read_bytes()
    text = None
    encoding_used = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            encoding_used = enc
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("latin-1", errors="replace")
        encoding_used = "latin-1"
    lines = [line for line in text.splitlines() if line.strip() != ""]
    delimiter = detect_delimiter(lines, ext)
    rows: list[list[str]] = []
    for line in lines:
        if delimiter == "":
            row = line.split()
        else:
            row = next(csv.reader([line], delimiter=delimiter))
        rows.append([str(v).strip() for v in row])
    width = max((len(r) for r in rows), default=0)
    ragged = 0
    for r in rows:
        if len(r) != width:
            ragged += 1
            r.extend([""] * (width - len(r)))
    meta = {"loader": "delimited", "encoding": encoding_used, "delimiter": delimiter or "whitespace",
            "raw_line_count": len(lines), "ragged_rows": ragged}
    return rows, meta


def _header_verdict(rows: list[list[str]]) -> tuple[str, dict[str, Any]]:
    if not rows:
        return "ambiguous", {"reason": "no rows"}
    if len(rows) < 2:
        return "no_header", {"reason": "only one row; cannot infer a header"}
    first = rows[0]
    rest = rows[1:]
    ncols = max(len(first), max((len(r) for r in rest), default=0))
    numeric_cols = []
    for ci in range(ncols):
        values = [r[ci] for r in rest if ci < len(r) and str(r[ci]).strip() not in ("",)]
        if not values:
            continue
        ratio = sum(1 for v in values if is_numeric_token(v)) / len(values)
        if ratio >= 0.8:
            numeric_cols.append(ci)
    if not numeric_cols:
        return "ambiguous", {"reason": "no numeric-dominant columns; header not inferable",
                             "numeric_columns": []}
    votes_header = []
    votes_no = []
    for ci in numeric_cols:
        if is_numeric_token(first[ci] if ci < len(first) else ""):
            votes_no.append(ci + 1)
        else:
            votes_header.append(ci + 1)
    if votes_header:
        policy = "header"
    else:
        policy = "no_header"
    return policy, {"numeric_columns_1based": [c + 1 for c in numeric_cols],
                    "header_votes_numeric_first_non_numeric": votes_header,
                    "no_header_votes_numeric_first_numeric": votes_no,
                    "rule": "if any numeric-dominant column has a non-numeric first cell -> header; "
                            "if all numeric-dominant first cells are numeric -> no header"}


def _column_names(header: list[str] | None, ncols: int, dictionary: dict[str, Any] | None,
                  dataset: dict[str, Any] | None, header_policy: str) -> tuple[list[str], dict[str, Any]]:
    info: dict[str, Any] = {"source": None, "original_header": header}
    if header_policy == "header" and header is not None:
        names = _unique_names(header)
        info["source"] = "header_row"
    elif dictionary and dictionary.get("column_names") and len(dictionary["column_names"]) == ncols:
        names = _unique_names(dictionary["column_names"])
        info["source"] = "data_dictionary"
    elif dataset and dataset.get("canonical_names") and len(dataset["canonical_names"]) == ncols:
        names = list(dataset["canonical_names"])
        info["source"] = "known_public_dataset_schema"
    else:
        names = [f"column_{i}" for i in range(1, ncols + 1)]
        info["source"] = "neutral_positional"
    return names, info


def _alias_map(columns: list[str], dataset: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    family = (dataset or {}).get("family")
    for col in columns:
        out[norm_key(col)] = col
    if family in KNOWN_ALIASES:
        for canonical, aliases in KNOWN_ALIASES[family].items():
            target = None
            for alias in [canonical] + aliases:
                nk = norm_key(alias)
                if nk in out:
                    target = out[nk]
                    break
            if target is None:
                for col in columns:
                    canonical_hit, _ = _find_alias(col, family)
                    if canonical_hit == canonical:
                        target = col
                        break
            if target:
                out[norm_key(canonical)] = target
                for alias in aliases:
                    out[norm_key(alias)] = target
    return out


def _build_frame(rows: list[list[str]], header_policy: str, columns: list[str]) -> pd.DataFrame:
    data_rows = rows[1:] if header_policy == "header" else rows
    if not data_rows:
        return pd.DataFrame(columns=columns)
    frame = pd.DataFrame(data_rows, columns=columns)
    if frame.shape[1] == 0:
        return frame
    return frame


def load_delimited(path: str, header_policy: str = "auto", dictionary: dict[str, Any] | None = None) -> dict[str, Any]:
    ext = Path(path).suffix.lower()
    rows, loader_meta = _read_delimited_rows(path, ext)
    if not rows:
        raise RuntimeError(f"empty data file: {path}")
    inferred_policy, evidence = _header_verdict(rows)
    if header_policy == "auto":
        policy = inferred_policy
    elif header_policy in ("header", "no_header"):
        policy = header_policy
        evidence["override"] = header_policy
    else:
        policy = inferred_policy
        evidence["note"] = f"unknown header_policy {header_policy}; used inference"
    if policy == "ambiguous" or inferred_policy == "ambiguous" and header_policy == "auto":
        # still provide a best-effort frame but mark it; runner blocks inference unless plan resolves
        actual_policy = "no_header"
        evidence["ambiguous_choice"] = actual_policy
    else:
        actual_policy = policy
    header_row = rows[0] if actual_policy == "header" else None
    ncols = max(len(r) for r in rows)
    # try dataset recognition on the data rows under the chosen policy
    data_rows = rows[1:] if actual_policy == "header" else rows
    dataset = detect_dataset(data_rows, path)
    if dataset is None and actual_policy == "header":
        # A file whose header was mistakenly considered data may be recognized with header=False.
        alt = detect_dataset(rows, path)
        if alt and alt.get("header_row_present"):
            dataset = alt
    columns, names_info = _column_names(header_row, ncols, dictionary, dataset, actual_policy)
    frame = _build_frame(rows, actual_policy, columns)
    frame, missing_meta = normalize_missing(frame)
    aliases = _alias_map(columns, dataset)
    return {"frame": frame, "rows": data_rows, "header_policy": actual_policy,
            "header_policy_requested": header_policy, "header_policy_inferred": inferred_policy,
            "header_evidence": evidence, "columns": columns, "column_names_info": names_info,
            "aliases": aliases, "dataset": dataset, "loader_meta": loader_meta,
            "data_rows_count": len(data_rows), "raw_column_count": ncols, "missing_meta": missing_meta}


def load_excel(path: str, header_policy: str = "auto", dictionary: dict[str, Any] | None = None) -> dict[str, Any]:
    sheets = pd.read_excel(path, sheet_name=None, header=None)
    if not sheets:
        raise RuntimeError(f"workbook has no sheets: {path}")
    # data-like sheet: largest row count
    sheet_name = max(sheets, key=lambda k: sheets[k].shape[0])
    raw = sheets[sheet_name]
    rows: list[list[str]] = []
    for row in raw.itertuples(index=False, name=None):
        rows.append(["" if (v is None or (isinstance(v, float) and math.isnan(v))) else str(v).strip() for v in row])
    inferred_policy, evidence = _header_verdict(rows)
    policy = inferred_policy if header_policy == "auto" else header_policy
    if policy == "ambiguous":
        actual_policy = "no_header"
        evidence["ambiguous_choice"] = actual_policy
    else:
        actual_policy = policy
    data_rows = rows[1:] if actual_policy == "header" else rows
    dataset = detect_dataset(data_rows, path)
    columns, names_info = _column_names(rows[0] if actual_policy == "header" else None,
                                        raw.shape[1], dictionary, dataset, actual_policy)
    frame = _build_frame(rows, actual_policy, columns)
    frame, missing_meta = normalize_missing(frame)
    return {"frame": frame, "header_policy": actual_policy, "header_policy_inferred": inferred_policy,
            "header_evidence": evidence, "columns": columns, "column_names_info": names_info,
            "aliases": _alias_map(columns, dataset), "dataset": dataset,
            "loader_meta": {"loader": "excel", "sheet": str(sheet_name), "sheets": list(sheets)},
            "data_rows_count": len(data_rows), "raw_column_count": int(raw.shape[1]),
            "missing_meta": missing_meta, "rows": rows}


def _sqlite_table_info(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    cur = conn.cursor()
    tables = [row[0] for row in cur.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
    infos = []
    for table in tables:
        try:
            cols = cur.execute(f'PRAGMA table_info("{table}")').fetchall()
            count = int(cur.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            sample = cur.execute(f'SELECT * FROM "{table}" LIMIT 100').fetchall()
        except Exception as exc:
            infos.append({"table": table, "error": _swallow_error(exc)})
            continue
        names = [c[1] for c in cols]
        # numeric-like columns based on up to 100 sampled rows
        numeric_cols = 0
        for idx in range(len(names)):
            vals = [r[idx] for r in sample if idx < len(r) and r[idx] is not None]
            vals = [v for v in vals if str(v).strip() != ""]
            if vals and sum(1 for v in vals if is_numeric_token(v)) / len(vals) >= 0.9:
                numeric_cols += 1
        infos.append({"table": table, "rows": count, "columns": names,
                      "numeric_columns": numeric_cols,
                      "non_data_name": bool(SQLITE_NON_DATA_RE.search(table))})
    return infos


def choose_sqlite_table(infos: list[dict[str, Any]], explicit_tables: list[str], task_text: str) -> dict[str, Any]:
    if explicit_tables:
        names = {i["table"] for i in infos}
        for name in explicit_tables:
            if name in names:
                return {"selected": name, "status": "explicit", "candidates": infos,
                        "reason": "case explicitly names this table"}
        return {"selected": None, "status": "explicit_missing", "candidates": infos,
                "reason": f"explicit table(s) {explicit_tables} not found"}
    data_like = [i for i in infos if "rows" in i and not i.get("non_data_name") and i.get("numeric_columns", 0) > 0]
    if not data_like:
        candidates = sorted([i for i in infos if "rows" in i], key=lambda i: (-i.get("rows", 0), i["table"]))
        if not candidates:
            return {"selected": None, "status": "no_table", "candidates": infos,
                    "reason": "database has no readable tables"}
        return {"selected": candidates[0]["table"], "status": "fallback_no_numeric_table",
                "candidates": infos, "reason": "no table with numeric-looking columns; selected largest table"}
    text_low = (task_text or "").lower()
    def score(item: dict[str, Any]) -> tuple:
        semantic = 0
        for name in [item["table"]] + list(item.get("columns") or []):
            nk = str(name).lower()
            if len(nk) >= 3 and nk in text_low:
                semantic += 1
        return (semantic, item.get("numeric_columns", 0), item.get("rows", 0), -len(item["table"]))
    ranked = sorted(data_like, key=score, reverse=True)
    best = ranked[0]
    ambiguous = len(ranked) > 1 and score(ranked[0]) == score(ranked[1])
    return {"selected": best["table"], "status": "ambiguous" if ambiguous else "selected",
            "candidates": infos, "ranked_data_tables": [r["table"] for r in ranked],
            "reason": "chose data-like table (skipping notes/readme/metadata) by "
                      "task/column semantic match, then numeric columns, then row count"}


def load_sqlite(path: str, table: str | None = None, explicit_tables: list[str] | None = None,
                task_text: str = "") -> dict[str, Any]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        infos = _sqlite_table_info(conn)
        tables = [table] if table else (explicit_tables or [])
        choice = choose_sqlite_table(infos, tables, task_text)
        selected = choice.get("selected")
        if not selected:
            raise RuntimeError(f"no usable sqlite table: {choice.get('reason')}")
        query = f'SELECT * FROM "{selected}"'
        frame = pd.read_sql_query(query, conn)
        columns = [str(c) for c in frame.columns]
        frame, missing_meta = normalize_missing(frame)
        dataset = detect_dataset(frame.astype(str).values.tolist(), path)
        return {"frame": frame, "header_policy": "header", "header_evidence": {"reason": "sqlite columns are named"},
                "columns": columns, "column_names_info": {"source": "sqlite_columns"},
                "aliases": _alias_map(columns, dataset), "dataset": dataset,
                "loader_meta": {"loader": "sqlite", "table": selected, "query": query,
                                "read_only": True, "tables": infos, "table_selection": choice},
                "data_rows_count": len(frame), "raw_column_count": len(columns),
                "missing_meta": missing_meta, "sqlite_table_selection": choice}
    finally:
        conn.close()


def _resolve_path(value: str, roots: list[str]) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if text.startswith("file://"):
        text = text[7:]
    p = Path(text)
    if p.is_absolute() and p.exists():
        return str(p.resolve())
    for root in roots:
        cand = Path(root) / text
        if cand.exists():
            return str(cand.resolve())
    return None


def _walk_data_paths(node: Any, path: str = "") -> list[tuple[str, list[str], str]]:
    """Return (path string, key path tokens, source kind) candidates."""
    out: list[tuple[str, list[str], str]] = []

    def walk(value: Any, tokens: list[str]) -> None:
        if isinstance(value, str):
            if value.strip().lower().endswith(DATA_EXTS):
                out.append((value.strip(), tokens, "string_path"))
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, tokens + [str(k)])
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item, tokens)

    walk(node, [])
    return out


def collect_case_data_refs(case: dict[str, Any] | None, roots: list[str]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    if not case:
        return refs
    for value, tokens, kind in _walk_data_paths(case):
        # Explicit case references are trusted; only skip obviously non-data
        # definition files (case/task/README/contract/dictionary). A DB or
        # snapshot whose filename contains "notes" can still be the data source.
        _base = Path(value).name.lower()
        if _base in EXACT_NON_DATA_NAMES:
            continue
        if _base.endswith((".md", ".yaml", ".yml")):
            continue
        resolved = _resolve_path(value, roots)
        if resolved:
            refs.append({"path": resolved, "declared": value, "key_path": ".".join(tokens),
                         "kind": kind})
    # de-duplicate by path+key
    seen = set()
    uniq = []
    for ref in refs:
        key = (ref["path"], ref["key_path"])
        if key not in seen:
            seen.add(key)
            uniq.append(ref)
    return uniq


def _explicit_table_names(case: dict[str, Any] | None) -> list[str]:
    tables: list[str] = []
    if not case:
        return tables
    def walk(value: Any, tokens: list[str]) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                kl = str(k).lower()
                if kl in ("table", "table_name", "tablename", "table_name_hint") and isinstance(v, str) \
                        and not v.lower().endswith(DATA_EXTS):
                    tables.append(v.strip())
                walk(v, tokens + [str(k)])
        elif isinstance(value, list):
            for item in value:
                walk(item, tokens)
    walk(case, [])
    return list(dict.fromkeys(tables))


def scan_data_files(input_dir: str) -> list[dict[str, Any]]:
    root = Path(input_dir)
    if not root.exists():
        return []
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        if p.suffix.lower() not in DATA_EXTS:
            continue
        if is_non_data_name(p.name) and p.suffix.lower() in (".csv", ".tsv", ".txt", ".json", ".data"):
            continue
        # avoid package assets from our own example directories when scanning /input
        out.append({"path": str(p.resolve()), "declared": None, "key_path": "scan",
                    "kind": "scan", "size": p.stat().st_size})
    return out


def _dictionary_names_from_obj(obj: Any) -> tuple[list[str], dict[str, Any]]:
    names: list[str] = []
    meta: dict[str, Any] = {}
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, str):
                names.append(item.strip())
            elif isinstance(item, dict):
                name = item.get("name") or item.get("column") or item.get("field") or item.get("variable")
                if isinstance(name, str):
                    names.append(name.strip())
                    meta[name] = {k: item.get(k) for k in ("unit", "description", "type", "label") if k in item}
    elif isinstance(obj, dict):
        # a dict may be {name: {unit, description}} or {columns: [...]}
        for key in ("columns", "variables", "fields", "column_names"):
            if key in obj:
                sub_names, sub_meta = _dictionary_names_from_obj(obj[key])
                if sub_names:
                    return sub_names, sub_meta
        for name, info in obj.items():
            if str(name).lower() in {"type", "title", "description", "required", "properties"}:
                continue
            if isinstance(info, str) and len(info) < 200:
                names.append(str(name))
                meta[str(name)] = {"description": info}
            elif isinstance(info, dict):
                names.append(str(name))
                meta[str(name)] = {k: info.get(k) for k in ("unit", "description", "type", "label") if k in info}
    return names, meta


def _add_missing_code(out: list[Any], value: Any) -> None:
    if value is None:
        return
    if isinstance(value, (list, tuple, set)):
        for item in value:
            _add_missing_code(out, item)
        return
    if isinstance(value, dict):
        for item in value.values():
            _add_missing_code(out, item)
        return
    if isinstance(value, (int, float, np.number)) and not isinstance(value, bool):
        if math.isfinite(float(value)):
            out.append(value)
        return
    text = str(value).strip()
    if not text:
        return
    low = text.lower()
    if low in NA_VALUES or re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text) or re.fullmatch(r"[A-Za-z?.#_-]{1,24}", text):
        out.append(text)


def _collect_missing_codes_from_obj(obj: Any, out: list[Any], depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(obj, dict):
        code_keys = {"missingcode", "missingcodes", "missingvalue", "missingvalues",
                     "navalue", "navalues", "nacode", "nacodes",
                     "missingindicator", "missingindicators",
                     "缺失编码", "缺失代码", "缺失值编码", "缺失值代码", "缺失标记"}
        for key, value in obj.items():
            nk = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(key).lower())
            if nk in code_keys:
                _add_missing_code(out, value)
            _collect_missing_codes_from_obj(value, out, depth + 1)
    elif isinstance(obj, list):
        for value in obj:
            _collect_missing_codes_from_obj(value, out, depth + 1)


def _collect_missing_codes_from_text(text: str, out: list[Any]) -> None:
    patterns = [
        r"(?:missing\s+(?:value\s+)?(?:code|marker|indicator)s?)\s*[:：=]\s*(.+)",
        r"(?:missing\s+values?\s+(?:is|are|was|were|recorded as|encoded as|coded as|represented by|denoted by))\s*[:：=]?\s*(.+)",
        r"(?:缺失(?:值)?(?:编码|代码|标记))\s*[:：=为]\s*(.+)",
        r"(?:缺失值)(?:记为|表示为|编码为|代码为|用)\s*[:：=]?\s*(.+)",
    ]
    for line in text.splitlines():
        if not re.search(r"missing|缺失", line, re.I):
            continue
        for pattern in patterns:
            match = re.search(pattern, line, re.I)
            if not match:
                continue
            fragment = match.group(1)
            tokens = re.findall(r"[-+]?\d+(?:\.\d+)?|\b(?:na|n/a|nan|null|none|nil|missing|空|无|缺失)\b",
                                 fragment, re.I)
            for token in tokens:
                _add_missing_code(out, token)
            break


def collect_dictionary(case: dict[str, Any] | None, input_dir: str) -> dict[str, Any]:
    names: list[str] = []
    units: dict[str, str] = {}
    meta: dict[str, Any] = {}
    missing_codes: list[Any] = []
    sources: list[str] = []
    texts: list[str] = []
    if case:
        _collect_missing_codes_from_obj(case, missing_codes)
        # structured columns/variables in case
        for key in ("columns", "variables", "fields", "data_dictionary", "dictionary", "codebook"):
            if key in case:
                obj = case[key]
                if isinstance(obj, str):
                    resolved = _resolve_path(obj, [input_dir]) if obj.lower().endswith((".md", ".txt", ".json", ".csv")) else None
                    if resolved:
                        texts.append(read_text(resolved, 20000)); sources.append(resolved)
                else:
                    n, m = _dictionary_names_from_obj(obj)
                    if n and not names:
                        names, meta = n, m
                    # recurse for nested {columns: ...}
    # dictionary-like files (explicit controlled names)
    root = Path(input_dir)
    if root.exists():
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.is_symlink():
                continue
            low = p.name.lower()
            if not re.search(r"(dictionary|codebook|variables|fields|column.*(desc|meta)|field.*desc)", low):
                continue
            if p.suffix.lower() not in (".md", ".txt", ".json", ".csv", ".tsv"):
                continue
            sources.append(str(p.resolve()))
            text = read_text(str(p), 20000)
            texts.append(text)
            if not names:
                if p.suffix.lower() == ".json":
                    try:
                        n, m = _dictionary_names_from_obj(json.loads(text))
                    except Exception:
                        n, m = [], {}
                elif p.suffix.lower() in (".csv", ".tsv"):
                    sep = "\t" if p.suffix.lower() == ".tsv" else ","
                    reader = csv.reader(io.StringIO(text), delimiter=sep)
                    rows = [r for r in reader if any(str(x).strip() for x in r)]
                    header = [h.strip().lower() for h in rows[0]] if rows else []
                    start = 1 if any(h in ("name", "field", "column", "variable", "column_name") for h in header) else 0
                    n = [r[0].strip() for r in rows[start:] if r and r[0].strip()]
                    m = {}
                else:
                    # Markdown table first column; skip separator rows.
                    n = []
                    m = {}
                    for line in text.splitlines():
                        if "|" not in line or re.match(r"^\s*\|?\s*:?-{2,}", line):
                            continue
                        cells = [c.strip() for c in line.strip().strip("|").split("|")]
                        if not cells or not cells[0]:
                            continue
                        first = cells[0].strip().strip("`")
                        if first.lower() in ("column", "field", "variable", "name", "变量", "字段"):
                            continue
                        if not re.match(r"^[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.() /%\-]*$", first):
                            continue
                        n.append(first)
                if n:
                    names, meta = n, m
    # units: accept unit from dictionary metadata; do not infer from dataset names or values
    for key, info in meta.items():
        if isinstance(info, dict) and info.get("unit"):
            units[str(key)] = str(info["unit"])
    _collect_missing_codes_from_obj(meta, missing_codes)
    for text in texts:
        _collect_missing_codes_from_text(text, missing_codes)
    # De-duplicate while preserving a stable order.
    seen: set[str] = set()
    unique_codes: list[Any] = []
    for code in missing_codes:
        key = str(code).strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique_codes.append(code)
    return {"column_names": names if names else None, "units": units, "column_meta": meta,
            "missing_codes": unique_codes, "sources": sources,
            "text_excerpt": "\n".join(texts)[:20000], "found": bool(names or texts)}


# ------------------------- contract normalization -------------------------
CONTRACT_META_KEYS = {"$schema", "$id", "title", "description", "type", "version", "additionalProperties",
                      "definitions", "$defs", "examples"}


def _field_spec_from_value(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        spec: dict[str, Any] = {"type": value.get("type"), "enum": value.get("enum"),
                                "description": value.get("description")}
        if spec["type"] is None and isinstance(value.get("properties"), dict):
            spec["type"] = "object"
        if spec["type"] is None and "items" in value:
            spec["type"] = "array"
        if isinstance(value.get("properties"), dict):
            spec["properties"] = {str(k): _field_spec_from_value(v)
                                  for k, v in value["properties"].items()}
        if isinstance(value.get("required"), list):
            spec["required"] = [str(x) for x in value["required"]]
        if "items" in value:
            spec["items"] = _field_spec_from_value(value["items"])
        return spec
    return {"type": value if isinstance(value, str) else None, "enum": None, "description": None}


def _extract_properties(schema: Any) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any]]:
    """Return (required, field specs for required+optional fields, nested specs).

    Supported contract shapes:
      * JSON Schema: properties + required (properties without required are optional)
      * JSON Schema properties only (all optional)
      * required_fields / required + optional_fields / optional, with optional properties
      * fields map: a plain mapping is all-required unless required/required_fields is given
      * list of field names / objects (objects may carry required: false)
    """
    required: list[str] = []
    specs: dict[str, dict[str, Any]] = {}
    raw_nested: dict[str, Any] = {}
    if isinstance(schema, list):
        optional_names: list[str] = []
        for item in schema:
            if isinstance(item, str):
                required.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("column")
                if isinstance(name, str):
                    if item.get("required", True) is False:
                        optional_names.append(name)
                    else:
                        required.append(name)
                    specs[name] = _field_spec_from_value(item)
        for name in optional_names:
            specs.setdefault(name, {})
        for name in required:
            specs.setdefault(name, {})
        return list(dict.fromkeys(required)), specs, raw_nested
    if not isinstance(schema, dict):
        return [], {}, {}

    explicit_required: list[str] = []
    explicit_optional: list[str] = []
    has_required_decl = False
    has_optional_decl = False
    for key in ("required_fields", "required"):
        if isinstance(schema.get(key), list):
            has_required_decl = True
            explicit_required.extend(str(x) for x in schema[key])
    for key in ("optional_fields", "optional"):
        if isinstance(schema.get(key), list):
            has_optional_decl = True
            explicit_optional.extend(str(x) for x in schema[key])
    has_explicit = has_required_decl or has_optional_decl

    if "fields" in schema:
        sub_required, sub_specs, sub_nested = _extract_properties(schema["fields"])
        specs.update(sub_specs)
        raw_nested.update(sub_nested)
        required = explicit_required if has_required_decl else sub_required
        for name in explicit_required + explicit_optional:
            specs.setdefault(name, {})
        required = list(dict.fromkeys(required))
        return required, specs, raw_nested

    if "properties" in schema and isinstance(schema["properties"], dict):
        specs.update({str(k): _field_spec_from_value(v) for k, v in schema["properties"].items()})
        for k, v in schema["properties"].items():
            if isinstance(v, dict) and isinstance(v.get("properties"), dict):
                raw_nested[str(k)] = v
        # In a JSON Schema, properties without required are optional. If the
        # contract also carries a non-standard required_fields list, honor it.
        required = explicit_required if has_explicit else []
        for name in explicit_required + explicit_optional:
            specs.setdefault(name, {})
        required = list(dict.fromkeys(required))
        return required, specs, raw_nested

    if has_explicit:
        for name in explicit_required + explicit_optional:
            specs.setdefault(name, {})
        return list(dict.fromkeys(explicit_required)), specs, raw_nested

    # Plain mapping: every non-metadata key is a requested field. This is
    # the least ambiguous way to interpret a field map object.
    for k, v in schema.items():
        if str(k) in CONTRACT_META_KEYS:
            continue
        required.append(str(k))
        specs[str(k)] = _field_spec_from_value(v)
    return list(dict.fromkeys(required)), specs, raw_nested


def normalize_contract_obj(obj: Any) -> dict[str, Any]:
    raw_type = type(obj).__name__
    if isinstance(obj, str):
        text = obj.strip()
        try:
            obj = json.loads(text)
            raw_type = "json_string"
        except Exception:
            # A comma/newline list is accepted only as a field list; no prose guessing.
            names = [x.strip() for x in re.split(r"[,\n]+", text) if x.strip()]
            if names and all(re.match(r"^[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.\u4e00-\u9fff]{0,60}$", n) for n in names):
                obj = names
                raw_type = "comma_list"
            else:
                return {"required_fields": [], "optional_fields": [], "fields": {},
                        "raw_type": raw_type, "raw": obj, "error": "contract string is not JSON or a field list"}
    required, specs, nested = _extract_properties(obj)
    optional = [x for x in specs if x not in required]
    return {"required_fields": required, "optional_fields": optional, "fields": specs,
            "raw_type": raw_type, "raw": obj, "nested_objects": nested}


def find_case_contract(case: dict[str, Any] | None) -> tuple[Any, str | None]:
    if not case:
        return None, None
    for key in ("output_contract", "outputContract", "contract"):
        if key in case and case[key] not in (None, "", [], {}):
            return case[key], f"case.json#{key}"
    # optional explicit file reference fields
    for key in ("output_contract_path", "contract_path", "output_contract_file"):
        if isinstance(case.get(key), str):
            return {"__file__": case[key]}, f"case.json#{key}"
    # Explicit nested contract references are common (e.g. case.metadata.*).
    def walk(node: Any, path: str, depth: int) -> tuple[Any, str | None]:
        if depth > 8:
            return None, None
        if isinstance(node, dict):
            for key in ("output_contract", "outputContract"):
                if key in node and node[key] not in (None, "", [], {}):
                    return node[key], f"case.json#{path}{key}"
            for key in ("output_contract_path", "contract_path", "output_contract_file"):
                if isinstance(node.get(key), str):
                    return {"__file__": node[key]}, f"case.json#{path}{key}"
            for key, value in node.items():
                found, found_path = walk(value, f"{path}{key}.", depth + 1)
                if found is not None:
                    return found, found_path
        elif isinstance(node, list):
            for i, value in enumerate(node):
                found, found_path = walk(value, f"{path}{i}.", depth + 1)
                if found is not None:
                    return found, found_path
        return None, None

    found, found_path = walk(case, "", 0)
    if found is not None:
        return found, found_path
    return None, None


def find_contract_file(input_dir: str, case: dict[str, Any] | None, roots: list[str]) -> str | None:
    for key in ("output_contract_file", "output_contract_path", "contract_file", "contract_path"):
        if case and isinstance(case.get(key), str):
            resolved = _resolve_path(case[key], roots)
            if resolved:
                return resolved
    for name in ("output_contract.json", "output_contract.md", "output_contract.txt",
                 "output-contract.json", "output-contract.md", "output-contract.txt",
                 "contract.json", "contract.md", "contract.txt",
                 "output_contract", "output-contract", "contract"):
        for root in roots + [input_dir]:
            cand = Path(root) / name
            if cand.is_file():
                return str(cand.resolve())
    # Also allow an explicit named contract file in a nested input folder.
    names = {"output_contract.json", "output_contract.md", "output_contract.txt",
             "output-contract.json", "output-contract.md", "output-contract.txt",
             "contract.json", "contract.md", "contract.txt",
             "output_contract", "output-contract", "contract"}
    for root in roots + [input_dir]:
        if not root or not Path(root).is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for name in sorted(names):
                if name in filenames:
                    return str((Path(dirpath) / name).resolve())
    return None


def parse_explicit_contract_file(path: str) -> Any:
    ext = Path(path).suffix.lower()
    text = read_text(path)
    if ext == ".json":
        return json.loads(text)
    if ext in (".md", ".txt", ""):
        try:
            direct = json.loads(text)
            if isinstance(direct, (dict, list)):
                return direct
        except Exception:
            pass
        # Explicit named contract file: parse a fenced JSON block if present.
        for m in re.finditer(r"```(?:json)?\s*(.+?)\s*```", text, re.S):
            try:
                candidate = json.loads(m.group(1))
                if isinstance(candidate, (dict, list)):
                    return candidate
            except Exception:
                continue
        # Markdown tables with a field/type/required header are the most
        # useful contract-document shape. Parse tables separately from bullets.
        parsed = _parse_contract_markdown_tables(text)
        if parsed and (parsed.get("properties") or parsed.get("fields")):
            parsed["source"] = path
            return parsed
        fields: list[str] = []
        for line in text.splitlines():
            if "|" in line and not re.match(r"^\s*\|?\s*:?-{2,}", line):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if cells and cells[0] and cells[0].lower() not in ("field", "字段", "name", "字段名"):
                    fields.append(cells[0].strip("`"))
            elif re.match(r"^\s*[-*]\s*[A-Za-z_][A-Za-z0-9_]*", line):
                fields.append(re.match(r"^\s*[-*]\s*([A-Za-z_][A-Za-z0-9_]*)", line).group(1))
        return {"fields": list(dict.fromkeys(fields)), "source": path}
    return None


def _norm_contract_cell(text: Any) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(text).strip().lower())


def _contract_type_from_text(text: Any) -> str | None:
    low = str(text or "").strip().lower().strip("`")
    if not low:
        return None
    if any(token in low for token in ("[]", "array", "list", "数组", "列表")):
        return "array"
    if any(token in low for token in ("bool", "布尔")):
        return "boolean"
    if any(token in low for token in ("integer", "int", "整数", "整型")):
        return "integer"
    if any(token in low for token in ("number", "float", "double", "decimal", "numeric", "数值", "数字", "浮点")):
        return "number"
    if any(token in low for token in ("object", "dict", "对象", "映射")):
        return "object"
    if any(token in low for token in ("string", "str", "text", "字符串", "文本")):
        return "string"
    return None


def _contract_required_cell(text: Any) -> bool:
    low = str(text or "").strip().lower()
    if low in ("no", "n", "false", "optional", "否", "可选", "非必填", "optional "):
        return False
    if any(token in low for token in ("optional", "可选", "非必填")):
        return False
    if low in ("", "yes", "y", "true", "required", "是", "必填", "必须", "mandatory"):
        return True
    if any(token in low for token in ("required", "必填", "必须", "mandatory")):
        return True
    return True


def _parse_contract_markdown_tables(text: str) -> dict[str, Any] | None:
    """Parse field/type/required tables from an explicit contract document."""
    lines = text.splitlines()
    properties: dict[str, dict[str, Any]] = {}
    required: list[str] = []
    optional: list[str] = []
    found_table_with_header = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if "|" not in line:
            i += 1
            continue
        if i + 1 >= len(lines) or "|" not in lines[i + 1] or not re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            i += 1
            continue
        header_cells = [c.strip() for c in line.strip().strip("|").split("|")]
        headers = [_norm_contract_cell(c) for c in header_cells]
        field_idx = next((j for j, h in enumerate(headers) if h in {
            "field", "fields", "name", "key", "fieldname", "outputfield", "outputkey",
            "字段", "字段名", "字段名称", "输出字段", "名称", "变量", "变量名"
        }), None)
        required_idx = next((j for j, h in enumerate(headers) if h in {
            "required", "require", "requiredfield", "mandatory", "必填", "是否必填", "必需", "必须", "是否必需"
        }), None)
        type_idx = next((j for j, h in enumerate(headers) if h in {
            "type", "datatype", "类型", "数据类型", "格式"
        }), None)
        desc_idx = next((j for j, h in enumerate(headers) if h in {
            "description", "desc", "说明", "描述", "备注", "定义", "含义"
        }), None)
        if field_idx is None:
            # Not a field-definition table. Avoid turning arbitrary markdown
            # tables (metrics, examples) into contract fields.
            i += 2
            continue
        found_table_with_header = True
        k = i + 2
        while k < len(lines) and "|" in lines[k]:
            cells = [c.strip() for c in lines[k].strip().strip("|").split("|")]
            if len(cells) <= field_idx:
                k += 1
                continue
            name = cells[field_idx].strip().strip("`*")
            if not name or name.lower() in ("field", "name", "字段", "字段名"):
                k += 1
                continue
            spec: dict[str, Any] = {"type": _contract_type_from_text(cells[type_idx]) if type_idx is not None and type_idx < len(cells) else None}
            if desc_idx is not None and desc_idx < len(cells):
                spec["description"] = cells[desc_idx]
            properties[name] = spec
            if required_idx is not None and required_idx < len(cells):
                req = _contract_required_cell(cells[required_idx])
            else:
                req = True
            if name not in required and name not in optional:
                (required if req else optional).append(name)
            k += 1
        i = k
    if not found_table_with_header or not properties:
        return None
    # The required column tells us which fields are mandatory. If no required
    # column was provided, every listed field is mandatory.
    return {"properties": properties, "required": required, "optional": optional}


def case_plan_to_v5(case: dict[str, Any] | None) -> dict[str, Any] | None:
    if not case:
        return None
    plan_obj = None
    for key in ("analysis_plan", "analysisPlan", "analysis_spec", "analysisSpec", "plan"):
        if key in case and case[key] not in (None, "", [], {}):
            plan_obj = case[key]
            break
    if plan_obj is None:
        return None
    if isinstance(plan_obj, dict):
        items = plan_obj.get("research_questions") or plan_obj.get("analyses") or plan_obj.get("questions")
        derive = plan_obj.get("derive") or plan_obj.get("binning")
        group_order = plan_obj.get("group_order") or {}
        extra = plan_obj
    else:
        items, derive, group_order, extra = plan_obj, case.get("derive"), case.get("group_order") or {}, {}
    if not isinstance(items, list):
        items = []
    questions = []
    for item in items:
        if not isinstance(item, dict):
            continue
        q = {
            "id": str(item.get("id") or f"Q{len(questions) + 1}"),
            "role": item.get("role") or ("primary" if not questions else "secondary"),
            "objective": item.get("objective") or item.get("question") or item.get("description"),
            "type": item.get("type") or item.get("analysis_type"),
            "outcome": item.get("outcome") or item.get("target") or item.get("target_column") or item.get("value_key"),
            "group": item.get("group") or item.get("group_by") or item.get("group_key") or item.get("class"),
            "x": item.get("x") or item.get("x_column") or item.get("x_key"),
            "y": item.get("y") or item.get("y_column") or item.get("y_key"),
            "paired_by": item.get("paired_by") or item.get("pair_id") or item.get("subject_id"),
            "method": item.get("method") or item.get("test") or item.get("test_name"),
            "fallbacks": item.get("fallbacks") or [],
            "alpha": item.get("alpha"),
            "multiple_comparison": item.get("multiple_comparison"),
            "effect_size": item.get("effect_size"),
            "ci_level": item.get("ci_level"),
            "assumptions": item.get("assumption_checks") or item.get("assumptions") or [],
            "missing_policy": item.get("missing_policy"),
            "duplicate_policy": item.get("duplicate_policy"),
            "plots": item.get("plots") or [],
            "posthoc": item.get("posthoc"),
            "source": "case",
        }
        if not q["type"]:
            if q["paired_by"]:
                q["type"] = "paired"
            elif q["outcome"] and q["group"]:
                q["type"] = "group_compare"
            elif q["x"] and q["y"]:
                q["type"] = "correlation"
            else:
                q["type"] = None
        questions.append(q)
    return {"case_plan_present": True, "questions": questions,
            "derive": derive if isinstance(derive, list) else [],
            "binning": plan_obj.get("binning") if isinstance(plan_obj, dict) else case.get("binning"),
            "group_order": group_order if isinstance(group_order, dict) else {},
            "extra": {k: v for k, v in (plan_obj.items() if isinstance(plan_obj, dict) else [])
                      if k not in ("research_questions", "analyses", "questions", "derive", "binning", "group_order")}}


def build_context(input_dir: str = "/input", case_path: str | None = None, task_path: str | None = None,
                  data_path: str | None = None, table: str | None = None,
                  header_policy: str = "auto", contract_path: str | None = None) -> dict[str, Any]:
    input_dir = str(Path(input_dir).resolve())
    roots = [input_dir, os.getcwd()]
    case_path = case_path or next((str(Path(input_dir) / n) for n in ("case.json",) if (Path(input_dir) / n).is_file()), None)
    task_path = task_path or next((str(Path(input_dir) / n) for n in ("task.md", "task.txt", "requirement.md", "instructions.md")
                                   if (Path(input_dir) / n).is_file()), None)
    case: dict[str, Any] = {}
    case_error = None
    if case_path and Path(case_path).is_file():
        try:
            loaded = load_json(case_path)
            case = loaded if isinstance(loaded, dict) else {"_root": loaded}
        except Exception as exc:
            case_error = _swallow_error(exc)
    task_text = read_text(task_path, 100000) if task_path and Path(task_path).is_file() else ""
    if isinstance(case.get("task"), str) and case["task"].strip():
        task_text = (task_text + "\n\n" + case["task"]).strip() if task_text else case["task"]
    task_text = task_text[:100000]

    case_roots = [input_dir]
    if case_path:
        case_roots.insert(0, str(Path(case_path).parent))
    declared_refs = collect_case_data_refs(case, case_roots + [input_dir])
    scan_refs = scan_data_files(input_dir)
    # Merge by path; keep declared labels.
    all_refs = list(declared_refs)
    seen = {r["path"] for r in all_refs}
    for r in scan_refs:
        if r["path"] not in seen:
            all_refs.append(r); seen.add(r["path"])
    if data_path:
        resolved = _resolve_path(data_path, case_roots + [input_dir, os.getcwd()])
        if resolved:
            all_refs.insert(0, {"path": resolved, "declared": data_path, "key_path": "cli", "kind": "cli"})
    if not all_refs:
        # embedded rows/table fallback
        inline = _inline_data_from_case(case)
        if inline:
            ctx = {"schema_version": SCHEMA_VERSION, "input_dir": input_dir, "case_path": case_path,
                   "task_path": task_path, "task_text": task_text, "case": case, "case_error": case_error,
                   "selected": {"kind": "inline", **inline}, "candidates": [],
                   "contract": _contract_from_case_or_file(case, input_dir, roots, contract_path),
                   "dictionary": collect_dictionary(case, input_dir),
                   "case_plan": case_plan_to_v5(case), "error": None}
            return ctx
        return {"schema_version": SCHEMA_VERSION, "input_dir": input_dir, "case_path": case_path,
                "task_path": task_path, "task_text": task_text, "case": case, "case_error": case_error,
                "selected": None, "candidates": all_refs,
                "contract": _contract_from_case_or_file(case, input_dir, roots, contract_path),
                "dictionary": collect_dictionary(case, input_dir),
                "case_plan": case_plan_to_v5(case), "error": "no data file was found"}

    explicit_tables = _explicit_table_names(case)
    # selection: explicit CLI data/table first; then case-declared; then SQLite if table hint; then scan.
    selected_ref = None
    selection_reason = None
    if data_path and any(r.get("kind") == "cli" for r in all_refs):
        selected_ref = next(r for r in all_refs if r.get("kind") == "cli")
        selection_reason = "CLI --data"
    elif table and any(r["path"].lower().endswith((".db", ".sqlite", ".sqlite3")) for r in all_refs):
        selected_ref = next(r for r in all_refs if r["path"].lower().endswith((".db", ".sqlite", ".sqlite3")))
        selection_reason = "sqlite table hint"
    elif case.get("db") or case.get("database") or case.get("sqlite") or case.get("sqlite_path") or explicit_tables:
        db_refs = [r for r in all_refs if r["path"].lower().endswith((".db", ".sqlite", ".sqlite3"))]
        if db_refs:
            selected_ref = db_refs[0]; selection_reason = "case database reference"
    if selected_ref is None and declared_refs:
        selected_ref = declared_refs[0]; selection_reason = "first case-declared data reference"
    if selected_ref is None and all_refs:
        selected_ref = all_refs[0]; selection_reason = "first discovered data file"
    dictionary = collect_dictionary(case, input_dir)
    contract = _contract_from_case_or_file(case, input_dir, roots, contract_path)
    ctx = {"schema_version": SCHEMA_VERSION, "input_dir": input_dir, "case_path": case_path,
           "task_path": task_path, "task_text": task_text, "case": case, "case_error": case_error,
           "candidates": all_refs, "selection_reason": selection_reason,
           "explicit_tables": explicit_tables, "dictionary": dictionary, "contract": contract,
           "case_plan": case_plan_to_v5(case), "error": None}
    if selected_ref is None:
        ctx.update({"selected": None, "error": "no data file was found"})
        return ctx
    table_for_load = table or (explicit_tables[0] if explicit_tables else None)
    try:
        loaded = load_any_source(selected_ref["path"], table=table_for_load, header_policy=header_policy,
                                 dictionary=dictionary, task_text=task_text)
    except Exception as exc:
        ctx.update({"selected": {"path": selected_ref["path"], "loader_error": _swallow_error(exc)},
                    "error": f"data load failed: {_swallow_error(exc)}"})
        return ctx
    loaded["selected_reference"] = selected_ref
    ctx["selected"] = loaded
    ctx["table_selection"] = loaded.get("sqlite_table_selection")
    return ctx


def _contract_from_case_or_file(case: dict[str, Any], input_dir: str, roots: list[str],
                                explicit_path: str | None) -> dict[str, Any]:
    raw, source = find_case_contract(case)
    if isinstance(raw, str) and raw.strip().lower().endswith((".json", ".md", ".txt")):
        maybe = _resolve_path(raw, roots + [input_dir])
        if maybe and Path(maybe).is_file():
            parsed = parse_explicit_contract_file(maybe)
            if parsed is not None:
                norm = normalize_contract_obj(parsed)
                norm["source"] = maybe
                return norm
    if raw is not None:
        norm = normalize_contract_obj(raw)
        norm["source"] = source
        return norm
    path = explicit_path
    if path:
        resolved = _resolve_path(path, roots + [input_dir])
        if resolved:
            path = resolved
    path = path or find_contract_file(input_dir, case, roots)
    if path and Path(path).is_file():
        raw_file = parse_explicit_contract_file(path)
        if raw_file is not None:
            norm = normalize_contract_obj(raw_file)
            norm["source"] = str(path)
            return norm
        return {"required_fields": [], "optional_fields": [], "fields": {}, "raw_type": "file",
                "raw": None, "source": str(path), "error": "contract file could not be parsed"}
    return {"required_fields": [], "optional_fields": [], "fields": {}, "raw_type": None,
            "raw": None, "source": None, "note": "no explicit output_contract was provided"}


def _inline_data_from_case(case: dict[str, Any] | None) -> dict[str, Any] | None:
    if not case:
        return None
    candidates = []
    for key in ("rows", "records", "data", "table"):
        val = case.get(key)
        if isinstance(val, list) and val and all(isinstance(x, (dict, list)) for x in val):
            candidates.append((key, val))
        elif isinstance(val, dict) and any(isinstance(v, list) for v in val.values()):
            candidates.append((key, val))
    if not candidates:
        return None
    key, val = candidates[0]
    if isinstance(val, dict):
        try:
            frame = pd.DataFrame(val)
        except Exception:
            return None
        header_policy = "header"
    else:
        if all(isinstance(x, dict) for x in val):
            frame = pd.DataFrame(val)
            header_policy = "header"
        else:
            width = max((len(x) for x in val), default=0)
            columns = [str(c) for c in (case.get("columns") or [])]
            if len(columns) != width:
                columns = [f"column_{i + 1}" for i in range(width)]
            frame = pd.DataFrame(val, columns=columns)
            header_policy = "no_header"
    frame, missing = normalize_missing(frame)
    return {"frame": frame, "header_policy": header_policy,
            "columns": [str(c) for c in frame.columns],
            "data_rows_count": len(frame), "missing_meta": missing,
            "loader_meta": {"loader": "inline", "case_key": key},
            "header_evidence": {"reason": "inline data from case.json"},
            "column_names_info": {"source": "inline_case_columns"},
            "aliases": {norm_key(c): str(c) for c in frame.columns}, "dataset": None}


def _apply_declared_missing(result: dict[str, Any], dictionary: dict[str, Any] | None) -> dict[str, Any]:
    codes = (dictionary or {}).get("missing_codes") or []
    if codes and isinstance(result.get("frame"), pd.DataFrame):
        frame, missing = normalize_missing(result["frame"], extra_tokens=codes)
        result["frame"] = frame
        meta = dict(result.get("missing_meta") or {})
        meta.update(missing)
        result["missing_meta"] = meta
    return result


def load_any_source(path: str, table: str | None = None, header_policy: str = "auto",
                    dictionary: dict[str, Any] | None = None, task_text: str = "") -> dict[str, Any]:
    ext = Path(path).suffix.lower()
    if ext in (".db", ".sqlite", ".sqlite3"):
        result = load_sqlite(path, table=table, task_text=task_text)
        result["source_path"] = str(Path(path).resolve())
        result["source_sha256"] = sha256_file(path)
        result["source_kind"] = ext.lstrip(".")
        return _apply_declared_missing(result, dictionary)
    if ext in (".xls", ".xlsx"):
        result = load_excel(path, header_policy=header_policy, dictionary=dictionary)
    elif ext == ".json":
        result = load_json_table(path, header_policy=header_policy, dictionary=dictionary)
    else:
        result = load_delimited(path, header_policy=header_policy, dictionary=dictionary)
    result["source_path"] = str(Path(path).resolve())
    result["source_sha256"] = sha256_file(path)
    result["source_kind"] = ext.lstrip(".")
    return _apply_declared_missing(result, dictionary)


def load_json_table(path: str, header_policy: str = "auto", dictionary: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = load_json(path)
    if isinstance(raw, list):
        if all(isinstance(x, dict) for x in raw):
            frame = pd.DataFrame(raw)
            rows = frame.astype(str).values.tolist()
            header_policy = "header"
        else:
            rows = [[str(v) for v in x] if isinstance(x, list) else [str(x)] for x in raw]
            header_policy, _ = _header_verdict(rows)
    elif isinstance(raw, dict):
        list_keys = [k for k, v in raw.items() if isinstance(v, list) and v and isinstance(v[0], (dict, list))]
        if not list_keys:
            raise RuntimeError("JSON object is not tabular")
        key = max(list_keys, key=lambda k: len(raw[k]))
        val = raw[key]
        if all(isinstance(x, dict) for x in val):
            frame = pd.DataFrame(val)
            rows = frame.astype(str).values.tolist()
            header_policy = "header"
        else:
            rows = [[str(v) for v in x] if isinstance(x, list) else [str(x)] for x in val]
            header_policy, _ = _header_verdict(rows)
    else:
        raise RuntimeError("JSON is not tabular")
    if header_policy == "header" and len(rows) >= 2:
        columns, names_info = _column_names(rows[0], len(rows[0]), dictionary, None, "header")
        frame = _build_frame(rows, "header", columns)
    else:
        columns, names_info = _column_names(None, len(rows[0]) if rows else 0, dictionary, None, "no_header")
        frame = _build_frame(rows, "no_header", columns)
    frame, missing = normalize_missing(frame)
    dataset = detect_dataset(frame.astype(str).values.tolist(), path)
    return {"frame": frame, "header_policy": header_policy,
            "header_evidence": {"reason": "inferred from JSON/table structure"},
            "columns": [str(c) for c in frame.columns], "column_names_info": names_info,
            "aliases": _alias_map([str(c) for c in frame.columns], dataset), "dataset": dataset,
            "loader_meta": {"loader": "json"}, "data_rows_count": len(frame),
            "raw_column_count": frame.shape[1], "missing_meta": missing,
            "source_path": str(Path(path).resolve()), "source_sha256": sha256_file(path),
            "source_kind": "json"}


# Backward-compatible simple entry points for scripts.
def prepare_bootstrap(input_dir: str = "/input", case_path: str | None = None, task_path: str | None = None,
                      data_path: str | None = None, table: str | None = None,
                      header_policy: str = "auto") -> dict[str, Any]:
    ctx = build_context(input_dir, case_path, task_path, data_path, table, header_policy)
    return ctx


if __name__ == "__main__":
    import sys
    ctx = prepare_bootstrap(*sys.argv[1:])
    print(json.dumps({"error": ctx.get("error"), "case_id": (ctx.get("case") or {}).get("case_id"),
                      "selected": (ctx.get("selected") or {}).get("source_path"),
                      "rows": (ctx.get("selected") or {}).get("data_rows_count")}, ensure_ascii=False))
