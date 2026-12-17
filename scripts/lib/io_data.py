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
        "data_candidates": [], "dictionary_text": [], "contract_fields": [],
        "contract_optional_fields": [], "missing_codes": [], "notes": [],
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
        info["contract_optional_fields"] = collect_contract_properties(raw)
        info["missing_codes"] = collect_missing_codes(raw)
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
    """Collect REQUIRED output field names declared inside case.json.

    JSON-Schema semantics are honoured: `properties` only defines which fields exist
    (they are optional unless listed in `required`); only `required` marks a field as
    mandatory. Contract objects (output_contract: {...}) list mandatory fields by key.
    """
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            properties = value.get("properties")
            required = value.get("required")
            looks_like_schema = isinstance(properties, dict) or str(value.get("type", "")).lower() == "object"
            if looks_like_schema and isinstance(required, (list, tuple)):
                found.extend(str(item).strip() for item in required
                             if isinstance(item, str) and item.strip())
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


def collect_contract_properties(node: Any) -> list[str]:
    """Collect field names declared under JSON-Schema `properties` (OPTIONAL unless also
    listed in `required`). Used for contract alias checking, never for mandatory checks."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            properties = value.get("properties")
            if isinstance(properties, dict):
                found.extend(str(k).strip() for k in properties if str(k).strip())
            for item in value.values():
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


MISSING_KEYS = {
    "missing_values", "missing_codes", "missingvalue", "missingvalues",
    "sentinel_values", "sentinel_codes", "sentinel", "na_values", "na_codes",
    "null_values", "null_codes", "missing_tokens", "missing_tokens_by_column",
}


def collect_missing_codes(node: Any) -> Any:
    """Collect dictionary-declared missing/sentinel tokens (list or {column: tokens})."""
    found: list[str] = []
    per_column: dict[str, set[str]] = {}

    def take(value: Any, column: str | None = None) -> None:
        if isinstance(value, (list, tuple, set)):
            items = list(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, (list, tuple, set, str)):
                    if isinstance(item, str):
                        values = re.split(r"[,\s]+", item)
                    else:
                        values = [str(v) for v in item]
                    for token in values:
                        token = str(token).strip()
                        if token:
                            per_column.setdefault(str(key).strip(), set()).add(token)
                else:
                    take(item, str(key))
            return
        else:
            items = [value]
        for item in items:
            token = str(item).strip()
            if not token:
                continue
            if column is None:
                found.append(token)
            else:
                per_column.setdefault(column, set()).add(token)

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).strip().lower() in MISSING_KEYS:
                    take(item)
                walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk(node)
    if per_column:
        return {column: sorted(tokens) for column, tokens in per_column.items()}
    return sorted(set(found))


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


def _table_semantic_score(table: dict[str, Any], text_lower: str) -> int:
    if not text_lower:
        return 0
    names = [str(table.get("table", ""))]
    names.extend(str(col.get("name", "")) for col in table.get("columns", []) if isinstance(col, dict))
    score = 0
    for name in names:
        for token in re.split(r"[^a-zA-Z0-9]+", name.lower()):
            if len(token) >= 3 and token in text_lower:
                score += 1
    return score


def read_sqlite(path: str, sql: str | None = None,
                task_text: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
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
            candidates = [t for t in table_info if "rows" in t]
            text_lower = (task_text or "").lower()
            scored = [(_table_semantic_score(t, text_lower), t.get("rows", 0), t) for t in candidates]
            scored.sort(key=lambda item: (-item[0], -item[1]))
            best = scored[0][2]
            method = "semantic_match" if scored and scored[0][0] > 0 else "largest_table"
            meta["table_candidates"] = [
                {"table": item[2].get("table"), "rows": item[1], "semantic_score": item[0]}
                for item in scored
            ]
            meta["table_selection"] = method
            query = f'SELECT * FROM "{best["table"]}"'
            meta["queries"].append({"sql": query, "source": method, "table": best["table"]})
        frame = pd.read_sql_query(query, conn)
    finally:
        conn.close()
    meta["rows"] = int(frame.shape[0])
    meta["columns"] = [str(c) for c in frame.columns]
    return frame, meta


def load_table(path: str, sql: str | None = None,
               task_text: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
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
        return read_sqlite(path, sql=sql, task_text=task_text)
    raise RuntimeError(f"unsupported data file extension: {path}")


CONTRACT_SKIP_TOKENS = {
    "json", "result", "output", "outputs", "fields", "field", "required", "contract",
    "the", "and", "for", "with", "case", "task", "type", "value", "values", "string",
    "number", "list", "object", "null", "true", "false", "example", "output_contract",
    "required_fields", "description", "properties", "items", "schema", "format",
    "交付", "输出契约", "字段", "说明", "类型",
}
CONTRACT_NAME_RE = re.compile(r"^[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.\u4e00-\u9fff]{0,59}$")


def _walk_contract_json(node: Any, add_required, add_optional=None) -> None:
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict):
            for key in properties:
                # properties = optional fields; required list decides what is mandatory
                (add_optional or add_required)(key)
        required = node.get("required")
        if isinstance(required, (list, tuple)):
            for item in required:
                if isinstance(item, str):
                    add_required(item)
        for key, item in node.items():
            if str(key).lower() in CONTRACT_KEYS:
                if isinstance(item, dict):
                    for name in item:
                        add_required(name)
                elif isinstance(item, (list, tuple)):
                    for entry in item:
                        if isinstance(entry, str):
                            add_required(entry)
                        elif isinstance(entry, dict):
                            name = entry.get("name") or entry.get("field") or entry.get("key")
                            if isinstance(name, str):
                                add_required(name)
                elif isinstance(item, str):
                    for part in re.split(r"[,\s]+", item):
                        add_required(part)
            _walk_contract_json(item, add_required, add_optional)
    elif isinstance(node, (list, tuple)):
        for item in node:
            _walk_contract_json(item, add_required, add_optional)


def parse_task_md(text: str | None) -> dict[str, Any]:
    """Extract the expected output fields from task.md.

    Recognised shapes: a keyword section ("输出契约"/"output_contract"/"required fields"),
    markdown tables inside that section, ```json fenced blocks (a contract object or a
    JSON Schema with properties/required), and inline `"required": [...]`/`"properties": {...}`
    fragments. Everything found is recorded with its source count in contract_sources.
    """
    info: dict[str, Any] = {"found": bool(text), "required_fields": [], "optional_fields": [],
                            "contract_excerpt": None, "units_mentioned": [], "notes": [],
                            "contract_sources": {}}
    if not text:
        return info
    lines = [line.rstrip() for line in text.splitlines()]
    lowered = [line.lower() for line in lines]
    fields: list[str] = []
    optional: list[str] = []

    def add(name: Any) -> None:
        name = str(name).strip().strip("`")
        if not name or name.lower() in CONTRACT_SKIP_TOKENS:
            return
        if not CONTRACT_NAME_RE.match(name):
            return
        if name not in fields:
            fields.append(name)

    def add_optional(name: Any) -> None:
        name = str(name).strip().strip("`")
        if not name or name.lower() in CONTRACT_SKIP_TOKENS:
            return
        if not CONTRACT_NAME_RE.match(name):
            return
        if name not in optional and name not in fields:
            optional.append(name)

    def bump(source: str, count: int) -> None:
        if count > 0:
            info["contract_sources"][source] = info["contract_sources"].get(source, 0) + count

    start = None
    for index, line in enumerate(lowered):
        if any(keyword in line for keyword in CONTRACT_KEYWORDS):
            if any(token in line for token in ("json", "字段", "field", "输出", "output", "result")):
                start = index
                break
    if start is not None:
        excerpt = lines[start:start + 60]
        info["contract_excerpt"] = "\n".join(excerpt)[:4000]
        before = len(fields)
        for line in excerpt[1:]:
            for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]{1,40}", line):
                if "_" in token and len(token) >= 3:
                    add(token)
            if line.strip().startswith("|"):
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if cells:
                    match = re.match(r"^`?([A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.\u4e00-\u9fff]{1,59})`?$",
                                     cells[0])
                    if match:
                        add(match.group(1))
        bump("keyword_section", len(fields) - before)

    for match in re.finditer(r"```(?:json|JSON)?\s*\n(.*?)```", text, re.S):
        block = match.group(1)
        try:
            obj = json.loads(block)
        except Exception:
            continue
        before = len(fields)
        _walk_contract_json(obj, add, add_optional)
        bump("json_code_block", len(fields) - before)

    for match in re.finditer(r'"required"\s*:\s*\[([^\]]*)\]', text):
        before = len(fields)
        for name in re.findall(r'"([A-Za-z_][A-Za-z0-9_.]{1,60})"', match.group(1)):
            add(name)
        bump("json_schema_required", len(fields) - before)

    for match in re.finditer(r'"properties"\s*:\s*\{(.*?)\}', text, re.S):
        before = len(optional)
        for name in re.findall(r'"([A-Za-z_][A-Za-z0-9_.]{1,60})"\s*:', match.group(1)):
            add_optional(name)
        bump("json_schema_properties_optional", len(optional) - before)

    info["required_fields"] = fields[:80]
    info["optional_fields"] = [name for name in optional if name not in fields][:80]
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


CONTRACT_DOC_SUFFIXES = (".json", ".md", ".txt", ".yaml", ".yml")
CONTRACT_DOC_SKIP = CONTRACT_SKIP_TOKENS | {
    "schema", "$schema", "$id", "id", "title", "description", "definitions", "defs",
    "fields", "field", "contents", "format", "source", "version", "metadata",
}


def _looks_like_field(name: str) -> bool:
    name = str(name).strip()
    if not name or name.lower() in CONTRACT_DOC_SKIP:
        return False
    return bool(CONTRACT_NAME_RE.match(name)) and len(name) <= 60


def parse_contract_document(text: str | None) -> dict[str, Any]:
    """Parse a standalone output-contract document (JSON schema/object or Markdown table/list).

    JSON-Schema semantics: `required` is mandatory, `properties` is optional.
    A plain JSON object with no schema markers is treated as {field: description} (all required).
    Markdown: field tables and bullet/"name:" lines are treated as required fields.
    """
    info: dict[str, Any] = {"required_fields": [], "optional_fields": [],
                            "source_kind": None, "notes": []}
    if not text:
        return info
    stripped = text.strip()
    obj: Any = None
    parsed_json = False
    try:
        obj = json.loads(stripped)
        parsed_json = True
    except Exception:
        parsed_json = False
    if parsed_json:
        info["source_kind"] = "json"
        required = collect_contract_fields(obj)
        optional = [name for name in collect_contract_properties(obj) if name not in required]
        if isinstance(obj, dict) and not required:
            schema_markers = {"properties", "required", "type", "$schema", "items"}
            if not any(key in obj for key in schema_markers):
                # plain {field: description} contract document
                plain = [str(key) for key in obj if _looks_like_field(str(key))]
                required = plain
            else:
                info["notes"].append("JSON contract has no `required` list; properties treated as optional")
        info["required_fields"] = required[:80]
        info["optional_fields"] = optional[:80]
        return info

    info["source_kind"] = "markdown"
    # Reuse task.md keyword-section parsing first (handles tables, fenced JSON, prose segments).
    parsed = parse_task_md(text)
    required = list(parsed.get("required_fields") or [])
    optional = list(parsed.get("optional_fields") or [])
    if not required:
        # Standalone table/list contract: first column of tables, bullets, and `name:` lines.
        found: list[str] = []
        for line in text.splitlines():
            stripped_line = line.strip()
            if not stripped_line:
                continue
            if stripped_line.startswith("|"):
                cells = [cell.strip() for cell in stripped_line.strip("|").split("|")]
                if cells:
                    name = re.match(r"^`?([A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.\u4e00-\u9fff]{0,59})`?$",
                                    cells[0])
                    if name and _looks_like_field(name.group(1)):
                        found.append(name.group(1))
                continue
            bullet = re.match(r"^[-*+]\s+`?([A-Za-z_][A-Za-z0-9_.]{0,59})`?", stripped_line)
            colon = re.match(r"^`?([A-Za-z_][A-Za-z0-9_.]{0,59})`?\s*[:：]", stripped_line)
            match = bullet or colon
            if match and _looks_like_field(match.group(1)):
                found.append(match.group(1))
        required = list(dict.fromkeys(required + found))
    info["required_fields"] = required[:80]
    info["optional_fields"] = [name for name in optional if name not in required][:80]
    return info


def discover_contract_files(roots: list[str], case: dict[str, Any] | None = None) -> list[str]:
    """Find standalone output-contract files in the case dir, /input, /app/work or cwd.

    Also honours contract-like file strings declared inside case.json. Never guesses
    the contract's contents; only discovers the file for parsing.
    """
    candidates: list[str] = []
    raw = (case or {}).get("raw")

    def walk_strings(node: Any) -> None:
        if isinstance(node, str):
            text = node.strip()
            if ("contract" in text.lower() and len(text) < 260
                    and text.lower().endswith(CONTRACT_DOC_SUFFIXES)):
                candidates.append(text)
        elif isinstance(node, dict):
            for item in node.values():
                walk_strings(item)
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk_strings(item)

    walk_strings(raw)
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            low = name.lower()
            if "contract" in low and low.endswith(CONTRACT_DOC_SUFFIXES):
                candidates.append(os.path.join(root, name))
    resolved: list[str] = []
    for candidate in candidates:
        path = resolve_path(candidate, roots)
        if path and path not in resolved:
            resolved.append(path)
    return resolved[:5]
