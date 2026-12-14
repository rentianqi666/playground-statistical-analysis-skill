"""Small helpers shared by the analysis pipeline (JSON-safe, hashing, rounding, logging)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import sys
import time
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jsonable(value: Any) -> Any:
    """Convert numpy / pandas scalars and containers into JSON-safe values."""
    if value is None:
        return None
    if isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    try:
        import numpy as np

        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.floating):
            value = float(value)
            return None if (math.isnan(value) or math.isinf(value)) else value
        if isinstance(value, np.bool_):
            return bool(value)
        if isinstance(value, np.ndarray):
            return [jsonable(v) for v in value.tolist()]
    except Exception:  # numpy not installed: fall through
        pass
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    try:
        import pandas as pd

        if value is pd.NaT:
            return None
        if pd.isna(value) if not isinstance(value, (dict, list)) else False:
            return None
    except Exception:
        pass
    try:
        return float(value)
    except Exception:
        return str(value)


def round_sig(value: Any, digits: int = 6) -> Any:
    """Round a number to `digits` significant digits; keeps None/NaN as None."""
    value = jsonable(value)
    if value is None:
        return None
    if isinstance(value, (int,)) and not isinstance(value, bool):
        return value
    if not isinstance(value, float):
        return value
    if value == 0:
        return 0.0
    return float(f"{value:.{digits}g}")


def p_value(value: Any) -> Any:
    value = jsonable(value)
    if value is None:
        return None
    value = max(0.0, min(1.0, float(value)))
    return float(f"{value:.6g}")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def read_text(path: str, limit: int = 2_000_000) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read(limit)


def write_json(path: str, data: Any) -> None:
    ensure_dir(os.path.dirname(path) or ".")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(jsonable(data), fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")


def write_text(path: str, text: str) -> None:
    ensure_dir(os.path.dirname(path) or ".")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


class RunLog:
    """Append-only run log: every warning and step that a reviewer may need."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.warnings: list[str] = []

    def info(self, message: str) -> None:
        self.lines.append(f"[{utc_now_iso()}] {message}")

    def warn(self, message: str) -> None:
        self.warnings.append(message)
        self.lines.append(f"[{utc_now_iso()}] WARNING {message}")

    def text(self) -> str:
        return "\n".join(self.lines) + ("\n" if self.lines else "")


def environment_report() -> dict[str, Any]:
    versions: dict[str, Any] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    for name in ("numpy", "pandas", "scipy", "matplotlib", "sqlite3"):
        try:
            module = __import__(name)
            versions[name] = getattr(module, "__version__", "unknown")
        except Exception:
            versions[name] = "not installed"
    return versions


def timed(callable_):
    start = time.time()
    value = callable_()
    return value, round(time.time() - start, 6)
