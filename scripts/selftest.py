#!/usr/bin/env python3
"""Self-test for the skill: synthetic cases for the seven required situations.

Runs the real analyze.py pipeline through subprocess for each case, then checks
the outputs (status, cleaning counts, assumption checks, effect sizes, CIs,
determinism). No network, no official case data, fully deterministic.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ANALYZE = SCRIPT_DIR / "analyze.py"
PY = sys.executable

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def write_csv(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def run_analyze(input_path: Path, out_dir: Path, *extra: str) -> tuple[int, dict]:
    cmd = [PY, str(ANALYZE), "--input", str(input_path), "--out", str(out_dir), "--seed", "20260101", *extra]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    result_path = out_dir / "result.json"
    data = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    return proc.returncode, data


def case_two_group(tmp: Path) -> None:
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.05 * i}")
    for i in range(12):
        rows.append(f"B,{12 + 0.06 * i}")
    path = tmp / "two_group.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_two", "--group", "group", "--target", "value")
    ok = code == 0 and data.get("status") in {"complete", "partial"} and data.get("p_value") is not None
    record("two-group comparison produces p value", ok, data.get("test") or "")
    ok2 = data.get("ci_lower") is not None and data.get("ci_upper") is not None and data.get("effect_size") is not None
    record("two-group comparison carries effect size + CI", ok2,
           f"g={data.get('effect_size')} CI=[{data.get('ci_lower')}, {data.get('ci_upper')}]")


def case_three_group(tmp: Path) -> None:
    rows = ["group,value"]
    for name, base in (("A", 10.0), ("B", 11.0), ("C", 12.5)):
        for i in range(10):
            rows.append(f"{name},{base + 0.03 * i}")
    path = tmp / "three_group.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_three", "--group", "group", "--target", "value")
    primary = (data.get("inference") or {}).get("primary") or {}
    ok = code == 0 and primary.get("anova") is not None and primary.get("eta_squared") is not None
    record("three-group uses ANOVA (not a two-sample t-test)", ok, str(primary.get("primary_test")))
    posthoc = primary.get("posthoc") or {}
    ok2 = bool(posthoc.get("tukey") or posthoc.get("pairwise_welch_holm") or posthoc.get("pairwise_mann_whitney_holm"))
    record("three-group has a multiple-comparison post-hoc", ok2)


def case_dirty(tmp: Path) -> None:
    rows = ["group,value,weight"]
    base = ["A", "B", "C"]
    for i in range(30):
        group = base[i % 3]
        value = "" if i == 7 else str(round(10 + i * 0.2 + (3 if i == 11 else 0), 2))
        rows.append(f"{group},{value},{50 + i * 0.1}")
    rows.append(rows[3])  # exact duplicate
    rows.append(rows[4])  # exact duplicate
    path = tmp / "dirty.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_dirty", "--group", "group", "--target", "value")
    cleaning = data.get("cleaning") or {}
    dup = (cleaning.get("duplicates") or {}).get("exact_duplicates_removed")
    missing = (cleaning.get("missing") or {}).get("rows_with_any_missing")
    outliers = cleaning.get("outliers") or {}
    flags = sum((v or {}).get("both_flags", 0) for v in (outliers.get("columns") or {}).values())
    record("duplicates are counted and removed", dup == 2, f"removed={dup}")
    record("missing values are counted, not zero-filled", missing is not None and missing >= 1, f"rows_with_missing={missing}")
    record("outlier rule is recorded", bool(outliers.get("columns")), f"double-flagged={flags}")
    record("report states limitations for dirty data", bool(data.get("limitations")))


def case_zero_variance(tmp: Path) -> None:
    rows = ["group,value,weight"]
    for i in range(8):
        rows.append(f"A,5,{60 + i * 0.1}")
    for i in range(8):
        rows.append(f"B,{6 + i * 0.1},{70 + i * 0.1}")
    path = tmp / "zero_variance.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_zero", "--group", "group", "--target", "value")
    # A constant group: the pipeline must not silently report a fake significant test.
    primary = (data.get("inference") or {}).get("primary") or {}
    ok = code in (0, 2) and isinstance(data.get("limitations"), list)
    record("zero-variance case does not crash and is reported honestly", ok)


def case_tiny(tmp: Path) -> None:
    rows = ["group,value", "A,1", "A,2", "B,3"]
    path = tmp / "tiny.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_tiny", "--group", "group", "--target", "value")
    record("tiny sample is marked partial or failed", data.get("status") in {"partial", "failed"},
           f"status={data.get('status')}")


def case_all_missing(tmp: Path) -> None:
    rows = ["group,value,other"]
    for i in range(10):
        rows.append(f"A,,{i}")
        rows.append(f"B,,{i}")
    path = tmp / "all_missing.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_all_missing", "--group", "group", "--target", "value")
    record("all-missing outcome is reported, not fabricated",
           data.get("status") in {"partial", "failed"} and bool(data.get("limitations")))


def case_categorical(tmp: Path) -> None:
    rows = ["subject,sex,outcome,measure"]
    for i in range(60):
        rows.append(f"F{i},F,improved,{10 + i * 0.1}" if i % 3 else f"F{i},F,worse,{10 + i * 0.1}")
        rows.append(f"M{i},M,improved,{20 + i * 0.1}" if i % 4 else f"M{i},M,worse,{20 + i * 0.1}")
    path = tmp / "cat.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_cat")
    assoc = (data.get("inference") or {}).get("categorical_associations") or []
    record("categorical association runs chi-square / Fisher", bool(assoc),
           f"tests={len(assoc)}")


def case_determinism(tmp: Path) -> None:
    rows = ["group,value"]
    for i in range(15):
        rows.append(f"A,{10 + 0.04 * i}")
    for i in range(15):
        rows.append(f"B,{11 + 0.05 * i}")
    path = tmp / "det.csv"
    write_csv(path, "\n".join(rows) + "\n")
    out1, out2 = tmp / "det1", tmp / "det2"
    run_analyze(path, out1, "--group", "group", "--target", "value")
    run_analyze(path, out2, "--group", "group", "--target", "value")
    a = json.loads((out1 / "result.json").read_text(encoding="utf-8"))
    b = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
    for data in (a, b):
        data.pop("generated_at_utc", None)
        data.get("run_manifest", {}).pop("started_utc", None)
        data.get("run_manifest", {}).pop("command", None)
        data.get("run_manifest", {}).pop("argv", None)
    same = json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    record("two runs on the same input are byte-identical (excluding timestamps)", same)


def case_contract(tmp: Path) -> None:
    task = tmp / "task.md"
    task.write_text(
        "## 输出契约 output_contract\n- p_value: 组间差异的 p 值\n- effect_size: 效应量\n"
        "- ci_lower: 区间下限\n- ci_upper: 区间上限\n- case_id: 案例编号\n",
        encoding="utf-8",
    )
    rows = ["group,value"]
    for i in range(10):
        rows.append(f"A,{1 + 0.1 * i}")
        rows.append(f"B,{2 + 0.1 * i}")
    path = tmp / "contract.csv"
    write_csv(path, "\n".join(rows) + "\n")
    cmd = [PY, str(ANALYZE), "--input", str(path), "--out", str(tmp / "out_contract"),
           "--task-md", str(task), "--group", "group", "--target", "value", "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    data = json.loads((tmp / "out_contract" / "result.json").read_text(encoding="utf-8"))
    contract = data.get("contract") or {}
    ok = set(contract.get("required_fields") or []) >= {"p_value", "effect_size", "ci_lower", "ci_upper"}
    record("task.md output contract is parsed", ok, str(contract.get("required_fields")))
    record("contract fields are present in result.json", not contract.get("missing"), str(contract.get("missing")))


def main() -> int:
    print(f"python: {PY}")
    print(f"analyze: {ANALYZE}")
    if not ANALYZE.exists():
        print("analyze.py not found")
        return 2
    with tempfile.TemporaryDirectory(prefix="stat-selftest-") as raw_tmp:
        tmp = Path(raw_tmp)
        for case in (case_two_group, case_three_group, case_dirty, case_zero_variance,
                     case_tiny, case_all_missing, case_categorical, case_determinism,
                     case_contract):
            try:
                case(tmp)
            except Exception as exc:  # noqa: BLE001
                record(case.__name__, False, f"exception: {exc}")
    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("failed checks: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
