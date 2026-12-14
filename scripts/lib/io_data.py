"""Data discovery and loading: CSV / TSV / Excel / JSON / SQLite, plus case.json and task.md parsing."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Any

import pandas as pd

DATA_EXTENSIONS = (
    ".csv", ".tsv", ".xlsx", ".xls", ".json", ".db", ".sqlite", ".sqlite3", ".parquet",
)

NA_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nil", "missing", "?", "-", "--", ".",
    "空", "缺失", "无", "#n/a", "inf", "-inf", "9999", "-9999", "999", "na ",
}

CONTRACT_KEYWORDS = (
    "输出契约", "output_contract", "output contract", "输出字段", "必须字段",
    "required fields", "required_fields", "交付字段", "result.json", "结果字段",
)

UNIT_PATTERN = re.compile(
    r"[\(\[]?\s*(μg|ug|µg|mg|g|kg|ng|ml|mL|uL|µL|μL|L|cm|mm|µm|um|nm|m|km|%|‰|"
    r"mol|mmol|μmol|µmol|kPa|MPa|Pa|bar|°C|°F|K|h|min|s|ms|year|day|week)\s*[\)\]]?",
    re.IGNORECASE,
)


def read_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return json.load(fh)


def parse_case_json(path: str | None) -> dict[str, Any]:
    """Load case.json; never fail the whole run because of a malformed file."""
    info: dict[str, Any] = {
        "path": path, "found": False, "raw": None, "case_id": None,
        "data_candidates": [], "dictionary_text": [], "contract_fields": [], "notes": [],
    }
    if not path or not os.path.isfile(path):
        return info
    try:
        raw = read_json(path)
    except Exception as exc:  # noqa: BLE001
        info["notes"].append(f"case.json could not be parsed: {exc}")
        return info
    info["found"] = True
    info["raw"] = raw
    if isinstance(raw, dict):
        for key in ("case_id", "caseId", "id", "case"):
            value = raw.get(key)
            if isinstance(value, str) and value.strip():
                info["case_id"] = value.strip()
                break
        info["data_candidates"] = collect_path_strings(raw)
        info["dictionary_text"] = collect_dictionary_strings(raw)
        info["contract_fields"] = collect_contract_fields(raw)
    elif isinstance(raw, list):
        info["data_candidates"] = collect_path_strings(raw)
    return info


def collect_path_strings(node: Any) -> list[str]:
    """Recursively collect strings that look like data file paths."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if len(text) < 260 and text.lower().endswith(DATA_EXTENSIONS):
                found.append(text)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk(node)
    # de-duplicate, keep order
    seen: set[str] = set()
    unique: list[str] = []
    for item in found:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def collect_dictionary_strings(node: Any) -> list[str]:
    """Collect descriptive strings that may define fields/units (not paths, not long prose)."""
    keys_of_interest = {
        "dictionary", "fields", "columns", "schema", "variables", "units", "unit",
        "description", "meaning", "label", "notes", "constraints", "semantics",
    }
    collected: list[str] = []

    def walk(value: Any, parent_key: str = "") -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(item, str(key).lower())
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item, parent_key)
        elif isinstance(value, str):
            if parent_key in keys_of_interest and 0 < len(value) <= 400:
                if not value.lower().endswith(DATA_EXTENSIONS):
                    collected.append(value.strip())

    walk(node)
    unique: list[str] = []
    for item in collected:
        if item not in unique:
            unique.append(item)
    return unique[:200]


CONTRACT_KEYS = {
    "output_contract", "outputcontract", "output_fields", "required_fields",
    "requiredfields", "contract_fields", "fields_required", "expected_fields",
}


def collect_contract_fields(node: Any) -> list[str]:
    """Collect required output field names declared inside case.json."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).strip().lower() in CONTRACT_KEYS:
                    if isinstance(item, (list, tuple)):
                        for entry in item:
                            if isinstance(entry, str) and entry.strip():
                                found.append(entry.strip())
                            elif isinstance(entry, dict):
                                name = entry.get("name") or entry.get("field") or entry.get("key")
                                if isinstance(name, str) and name.strip():
                                    found.append(name.strip())
                    elif isinstance(item, dict):
                        found.extend(str(k).strip() for k in item if str(k).strip())
                    elif isinstance(item, str):
                        found.extend(part.strip() for part in re.split(r"[,\s]+", item) if part.strip())
                walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk(node)
    unique: list[str] = []
    for item in found:
        if item and item not in unique and len(item) <= 60:
            unique.append(item)
    return unique[:80]


def resolve_path(candidate: str, roots: list[str]) -> str | None:
    if os.path.isabs(candidate):
        return candidate if os.path.isfile(candidate) else None
    for root in roots:
        attempt = os.path.normpath(os.path.join(root, candidate))
        if os.path.isfile(attempt):
            return attempt
    return None


def scan_for_data_files(roots: list[str], limit: int = 50) -> list[str]:
    found: list[str] = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", "node_modules"}]
            for name in filenames:
                if name.lower().endswith(DATA_EXTENSIONS) and not name.lower().endswith(".json"):
                    found.append(os.path.join(dirpath, name))
            if len(found) >= limit:
                return sorted(set(found))[:limit]
    return sorted(set(found))[:limit]


def detect_unit(column_name: str) -> str | None:
    match = UNIT_PATTERN.search(str(column_name))
    if not match:
        return None
    unit = match.group(1)
    if unit.lower() in {"h", "min", "s", "ms", "year", "day", "week", "m", "km", "l", "g", "kg", "k"}:
        # A bare single-letter unit is too weak a signal on its own; require brackets.
        if not re.search(r"[\(\[]\s*[^)\]]+[\)\]]", str(column_name)):
            return None
    return unit


def read_csv_like(path: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    meta: dict[str, Any] = {"loader": "csv", "encodings_tried": []}
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030", "latin-1"):
        meta["encodings_tried"].append(encoding)
        try:
            frame = pd.read_csv(path, sep=None, engine="python", encoding=encoding)
            if frame.shape[1] == 1:
                sep = "\t" if path.lower().endswith(".tsv") else None
                frame = pd.read_csv(path, sep=sep, engine="python", encoding=encoding)
            if frame.shape[0] == 0 and frame.shape[1] == 0:
                raise ValueError("empty table")
            meta["encoding"] = encoding
            meta["rows"] = int(frame.shape[0])
            meta["columns"] = [str(c) for c in frame.columns]
            return frame, meta
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    raise RuntimeError(f"could not read delimited file {path}: {last_error}")


def read_excel(path: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    meta: dict[str, Any] = {"loader": "excel"}
    try:
        sheets = pd.read_excel(path, sheet_name=None)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not read workbook {path}: {exc}") from exc
    if not sheets:
        raise RuntimeError(f"workbook {path} has no sheets")
    name = sorted(sheets, key=lambda s: len(sheets[s]))[-1]
    frame = sheets[name]
    meta.update({"sheet": str(name), "sheets": [str(s) for s in sheets],
                 "rows": int(frame.shape[0]), "columns": [str(c) for c in frame.columns]})
    return frame, meta


def read_json_table(path: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    raw = read_json(path)
    meta: dict[str, Any] = {"loader": "json"}
    if isinstance(raw, list):
        frame = pd.DataFrame(raw)
    elif isinstance(raw, dict):
        list_keys = [k for k, v in raw.items() if isinstance(v, list) and v and isinstance(v[0], (dict, list))]
        if list_keys:
            key = max(list_keys, key=lambda k: len(raw[k]))
            frame = pd.DataFrame(raw[key])
            meta["list_key"] = key
        else:
            frame = pd.DataFrame([raw])
    else:
        raise RuntimeError(f"JSON at {path} is not tabular")
    meta["rows"] = int(frame.shape[0])
    meta["columns"] = [str(c) for c in frame.columns]
    return frame, meta


def read_sqlite(path: str, sql: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    meta: dict[str, Any] = {"loader": "sqlite", "tables": [], "queries": []}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        tables = [row[0] for row in cur.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
        table_info: list[dict[str, Any]] = []
        for table in tables:
            try:
                columns = cur.execute(f'PRAGMA table_info("{table}")').fetchall()
                count = cur.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            except Exception as exc:  # noqa: BLE001
                table_info.append({"table": table, "error": str(exc)})
                continue
            table_info.append({
                "table": table,
                "rows": int(count),
                "columns": [{"name": c[1], "type": c[2], "pk": bool(c[5])} for c in columns],
            })
        meta["tables"] = table_info
        if sql:
            query = sql
            meta["queries"].append({"sql": query, "source": "argument"})
        else:
            if not table_info:
                raise RuntimeError(f"database {path} has no tables")
            best = sorted([t for t in table_info if "rows" in t], key=lambda t: t["rows"], reverse=True)[0]
            query = f'SELECT * FROM "{best["table"]}"'
            meta["queries"].append({"sql": query, "source": "largest_table", "table": best["table"]})
        frame = pd.read_sql_query(query, conn)
    finally:
        conn.close()
    meta["rows"] = int(frame.shape[0])
    meta["columns"] = [str(c) for c in frame.columns]
    return frame, meta


def load_table(path: str, sql: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    lower = path.lower()
    if lower.endswith((".csv", ".tsv", ".txt")):
        return read_csv_like(path)
    if lower.endswith((".xlsx", ".xls")):
        return read_excel(path)
    if lower.endswith(".parquet"):
        frame = pd.read_parquet(path)
        return frame, {"loader": "parquet", "rows": int(frame.shape[0]),
                       "columns": [str(c) for c in frame.columns]}
    if lower.endswith(".json"):
        return read_json_table(path)
    if lower.endswith((".db", ".sqlite", ".sqlite3")):
        return read_sqlite(path, sql=sql)
    raise RuntimeError(f"unsupported data file extension: {path}")


def parse_task_md(text: str | None) -> dict[str, Any]:
    """Extract the expected output fields and any stated constraints from task.md."""
    info: dict[str, Any] = {"found": bool(text), "required_fields": [], "contract_excerpt": None,
                            "units_mentioned": [], "notes": []}
    if not text:
        return info
    lines = [line.rstrip() for line in text.splitlines()]
    lowered = [line.lower() for line in lines]
    start = None
    for index, line in enumerate(lowered):
        if any(keyword in line for keyword in CONTRACT_KEYWORDS):
            if any(token in line for token in ("json", "字段", "field", "输出", "output", "result")):
                start = index
                break
    if start is not None:
        excerpt = lines[start:start + 40]
        info["contract_excerpt"] = "\n".join(excerpt)[:4000]
        fields: list[str] = []
        skip_tokens = {"json", "result", "output", "outputs", "fields", "field",
                       "required", "contract", "the", "and", "for", "with", "case",
                       "task", "type", "value", "values", "string", "number", "list",
                       "object", "null", "true", "false", "example", "output_contract",
                       "required_fields", "交付", "输出契约", "字段"}
        for line in excerpt[1:]:
            for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]{1,40}", line):
                token_lower = token.lower()
                if token_lower in skip_tokens:
                    continue
                if "_" in token and len(token) >= 3:
                    fields.append(token)
        seen: set[str] = set()
        info["required_fields"] = [f for f in fields if not (f in seen or seen.add(f))][:60]
    for match in UNIT_PATTERN.finditer(text):
        unit = match.group(1)
        if unit not in info["units_mentioned"]:
            info["units_mentioned"].append(unit)
    if not info["required_fields"]:
        info["notes"].append(
            "task.md did not expose a machine-readable output contract; "
            "result.json keeps its full evidence schema plus common top-level aliases."
        )
    return info
