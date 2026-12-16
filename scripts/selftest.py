#!/usr/bin/env python3
"""Self-test for the skill: synthetic cases for the seven required situations.

Runs the real analyze.py pipeline through subprocess for each case, then checks
the outputs (status, cleaning counts, assumption checks, effect sizes, CIs,
determinism). No network, no official case data, fully deterministic.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ANALYZE = SCRIPT_DIR / "analyze.py"
PY = sys.executable
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from lib import stats_core  # noqa: E402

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
    record("zero variance group is recorded explicitly",
           "A" in ((primary.get("zero_variance") or {}).get("groups") or []),
           str(primary.get("zero_variance")))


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


def case_primary_mapping(tmp: Path) -> None:
    rows = ["group,value"]
    for v in (1.0, 1.01, 1.02, 1.03, 10.0):
        rows.append(f"A,{v}")
    for v in (1.0, 1.001, 1.002, 1.003, 11.0):
        rows.append(f"B,{v}")
    path = tmp / "mw.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_mw", "--group", "group", "--target", "value")
    primary = (data.get("inference") or {}).get("primary") or {}
    mw_p = (primary.get("mann_whitney") or {}).get("p")
    ok = "Mann-Whitney" in str(data.get("test")) and data.get("p_value") == mw_p
    record("Mann-Whitney primary: p_value equals the MW p (not Welch)", ok, str(data.get("test")))
    record("Mann-Whitney primary: effect size is rank-biserial",
           str(data.get("effect_size_name") or "").lower().startswith("rank-biserial"),
           str(data.get("effect_size_name")))
    record("dual track: p_value == p_value_primary (MW), p_value_legacy == Welch p",
           data.get("p_value") == data.get("p_value_primary") == mw_p
           and data.get("p_value_legacy") == (primary.get("ttest_welch") or {}).get("p"),
           f"p={data.get('p_value')} primary={data.get('p_value_primary')} "
           f"legacy={data.get('p_value_legacy')}")

    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.05 * i}")
    for i in range(12):
        rows.append(f"B,{12 + 0.06 * i}")
    path = tmp / "student.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_student", "--group", "group", "--target", "value")
    primary = (data.get("inference") or {}).get("primary") or {}
    student_p = (primary.get("ttest_student") or {}).get("p")
    record("Student primary: p_value equals the Student t p",
           "Student" in str(data.get("test")) and data.get("p_value") == student_p,
           str(data.get("test")))

    rows = ["group,value"]
    for i in range(20):
        rows.append(f"A,{1 + i * 0.001:.3f}")
    for i in range(10):
        rows.append(f"A,{50 + i}")
    for i in range(20):
        rows.append(f"B,{2 + i * 0.001:.3f}")
    for i in range(10):
        rows.append(f"B,{51 + i}")
    path = tmp / "welch.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_welch", "--group", "group", "--target", "value")
    primary = (data.get("inference") or {}).get("primary") or {}
    welch_p = (primary.get("ttest_welch") or {}).get("p")
    record("Welch primary: p_value equals the Welch t p",
           "Welch" in str(data.get("test")) and data.get("p_value") == welch_p,
           str(data.get("test")))


def case_p_zero(tmp: Path) -> None:
    record("first_not_none keeps 0.0 (no truthiness on p values)",
           stats_core.first_not_none(0.0, 0.5) == 0.0)
    synthetic = stats_core.primary_result({
        "primary_test": "Student t-test (normal in both groups, Levene p>0.05)",
        "ttest_student": {"t": 9.9, "df": 10, "p": 0.0},
        "effect_size_primary": {"name": "Hedges' g", "value": 0.5, "ci95": [-0.1, 1.1]},
    })
    record("primary_result keeps p=0.0 instead of dropping it",
           synthetic.get("p_raw") == 0.0, str(synthetic.get("p_raw")))
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{1 + i * 0.000001:.6f}")
    for i in range(12):
        rows.append(f"B,{1000000000000 + i * 0.01:.2f}")
    path = tmp / "pzero.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_pzero", "--group", "group", "--target", "value")
    canonical = data.get("primary_result") or {}
    ok = data.get("p_value") is not None and data.get("p_value") == canonical.get("p_raw")
    record("tiny p value is preserved and matches primary_result", ok,
           f"p={data.get('p_value')} canonical={canonical.get('p_raw')}")


def case_paired(tmp: Path) -> None:
    rows = ["subject,pre,post"]
    for i in range(16):
        pre = 10 + i * 0.3
        post = pre - 1.2 - (i % 4) * 0.05
        rows.append(f"{i},{pre:.3f},{post:.3f}")
    path = tmp / "paired.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_paired", "--paired", "--pair-col", "subject",
                             "--target", "pre", "--paired-with", "post")
    ok = (data.get("analysis") or {}).get("design") == "paired comparison" and data.get("p_value") is not None
    record("paired design runs paired t / Wilcoxon and reports a p value", ok, str(data.get("test")))
    paired = (data.get("inference") or {}).get("paired") or {}
    record("paired result carries difference summary and an effect size",
           bool(paired.get("mean_difference")) and bool(paired.get("effect_size_primary")),
           f"n_pairs={paired.get('n_pairs')}")
    code, data2 = run_analyze(path, tmp / "out_paired_bad", "--paired")
    record("--paired without pair args is refused, not silently treated as independent",
           data2.get("test") is None
           and any("配对分析未执行" in str(x) for x in (data2.get("limitations") or [])))


def case_alpha(tmp: Path) -> None:
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.1 * i:.2f}")
    for i in range(12):
        rows.append(f"B,{10.45 + 0.1 * i:.2f}")
    path = tmp / "alpha.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_alpha", "--group", "group", "--target", "value",
                             "--alpha", "0.01")
    alpha = (data.get("analysis") or {}).get("alpha")
    conclusion = str(data.get("conclusion") or "")
    significant = data.get("p_value") is not None and data.get("p_value") < 0.01
    ok = (alpha == 0.01 and "α=0.01" in conclusion
          and (("未达到" not in conclusion and "具有统计学意义" in conclusion) == significant))
    record("--alpha 0.01 propagates to analysis, conclusion and decisions", ok,
           f"alpha={alpha} p={data.get('p_value')}")


def case_missing_codes(tmp: Path) -> None:
    case_path = tmp / "case_missing.json"
    case_path.write_text(json.dumps({
        "case_id": "missing-codes", "files": ["mc.csv"], "missing_values": ["9999"],
        "output_contract": {"p_value": "p"},
    }), encoding="utf-8")
    rows = ["group,value"]
    for i in range(10):
        rows.append(f"A,{10 + i * 0.1:.2f}")
    rows.append("A,9999")
    for i in range(10):
        rows.append(f"B,{11 + i * 0.1:.2f}")
    path = tmp / "mc.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_mc", "--case-json", str(case_path),
                             "--group", "group", "--target", "value")
    replaced = ((data.get("cleaning") or {}).get("na_tokens") or {}).get("na_tokens_replaced") or {}
    record("case.json missing_values codes are applied (9999 -> NA)",
           replaced.get("value", 0) >= 1, str(replaced))


def case_duplicate_ids(tmp: Path) -> None:
    rows = ["id,group,value"]
    for i in range(20):
        rows.append(f"{i},{'A' if i % 2 == 0 else 'B'},{10 + i * 0.1:.2f}")
    rows.append("0,A,10.05")
    path = tmp / "dupids.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_dupids", "--group", "group", "--target", "value")
    duplicate_ids = ((data.get("cleaning") or {}).get("duplicates") or {}).get("duplicate_ids") or {}
    record("duplicate identifiers are reported separately from duplicate rows",
           bool(duplicate_ids.get("id")), str(duplicate_ids))


def case_numeric_class_group(tmp: Path) -> None:
    rows = ["class,feature_a,feature_b"]
    for i in range(24):
        cls = i % 3
        rows.append(f"{cls},{10 + cls + i * 0.01:.2f},{20 + cls * 2 + i * 0.02:.2f}")
    path = tmp / "wine_like.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_wine", "--target", "feature_a")
    vt = (data.get("data") or {}).get("variable_types") or {}
    record("numeric-coded class column is treated as a grouping candidate",
           "class" in (vt.get("group_like_numeric") or []) and data.get("p_value") is not None,
           str(vt.get("group_like_numeric")))


def case_fisher_primary(tmp: Path) -> None:
    rows = ["subject,sex,outcome,measure"]
    pairs = [("F", "improved")] + [("F", "worse")] * 4 + [("M", "improved")] * 4 + [("M", "worse")]
    for index, (sex, outcome) in enumerate(pairs):
        rows.append(f"{index},{sex},{outcome},{10 + index * 0.1:.2f}")
    path = tmp / "fisher.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_fisher")
    associations = (data.get("inference") or {}).get("categorical_associations") or []
    entry = associations[0]["result"] if associations else {}
    fisher_p = (entry.get("fisher_exact") or {}).get("p")
    ok = "Fisher" in str(entry.get("primary_test")) and entry.get("primary_p") == fisher_p
    record("2x2 with expected counts <5 makes Fisher the primary p", ok,
           f"primary_test={entry.get('primary_test')} p={entry.get('primary_p')} fisher={fisher_p}")


def case_contract_schema(tmp: Path) -> None:
    task = tmp / "task_schema.md"
    task.write_text(
        "# Task\nThe output contract follows this JSON Schema:\n\n"
        "```json\n"
        '{"type":"object","required":["case_id","p_value","effect_size"],'
        '"properties":{"case_id":{"type":"string"},"p_value":{"type":"number"},'
        '"effect_size":{"type":"number"}}}\n'
        "```\n",
        encoding="utf-8",
    )
    rows = ["group,value"]
    for v in (1.0, 1.01, 1.02, 1.03, 10.0):
        rows.append(f"A,{v}")
    for v in (1.0, 1.001, 1.002, 1.003, 11.0):
        rows.append(f"B,{v}")
    path = tmp / "schema.csv"
    write_csv(path, "\n".join(rows) + "\n")
    cmd = [PY, str(ANALYZE), "--input", str(path), "--out", str(tmp / "out_schema"),
           "--task-md", str(task), "--group", "group", "--target", "value", "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    data = json.loads((tmp / "out_schema" / "result.json").read_text(encoding="utf-8"))
    fields = (data.get("contract") or {}).get("required_fields") or []
    record("JSON-Schema contract (required/properties) is parsed",
           set(fields) >= {"case_id", "p_value", "effect_size"}, str(fields))


def case_default_discovery(tmp: Path) -> None:
    work = tmp / "auto"
    work.mkdir()
    (work / "case.json").write_text(json.dumps({
        "case_id": "auto-detect", "files": ["data.csv"],
    }), encoding="utf-8")
    (work / "task.md").write_text(
        "## 输出契约\n- p_value: 主检验 p 值\n- case_id: 案例编号\n", encoding="utf-8")
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.05 * i}")
    for i in range(12):
        rows.append(f"B,{12 + 0.06 * i}")
    (work / "data.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    cmd = [PY, str(ANALYZE), "--out", str(work / "out"), "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, cwd=str(work), timeout=300)
    data = json.loads((work / "out" / "result.json").read_text(encoding="utf-8"))
    discovery = (data.get("sources") or {}).get("input_discovery") or {}
    ok = (data.get("case_id") == "auto-detect"
          and discovery.get("task_md") is not None
          and "p_value" in ((data.get("contract") or {}).get("required_fields") or []))
    record("zero-argument run finds case.json/task.md/data under the working directory", ok,
           str(discovery))


def case_sqlite_failure(tmp: Path) -> None:
    db_path = tmp / "lab.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE lab (id INTEGER PRIMARY KEY, x REAL, y REAL)")
        conn.executemany("INSERT INTO lab (x, y) VALUES (?, ?)",
                         [(float(i), float(i * 2)) for i in range(10)])
        conn.commit()
    finally:
        conn.close()
    cmd = [PY, str(ANALYZE), "--input", str(db_path), "--sql", "SELECT * FROM missing_table",
           "--out", str(tmp / "out_sqlite"), "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    data = json.loads((tmp / "out_sqlite" / "result.json").read_text(encoding="utf-8"))
    tables = ((data.get("data") or {}).get("source") or {}).get("tables") or []
    ok = data.get("status") == "partial" and any(t.get("table") == "lab" for t in tables)
    record("SQLite query failure -> partial with the visible table list", ok,
           f"status={data.get('status')} tables={[t.get('table') for t in tables]}")


def case_contract_alias(tmp: Path) -> None:
    task = tmp / "task_alias.md"
    task.write_text(
        "## 输出契约 output_contract\n"
        "- case_id: 案例编号\n- p_value: 主检验 p 值\n- effect_name: 效应量名称\n",
        encoding="utf-8",
    )
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.05 * i}")
    for i in range(12):
        rows.append(f"B,{12 + 0.06 * i}")
    path = tmp / "alias.csv"
    write_csv(path, "\n".join(rows) + "\n")
    cmd = [PY, str(ANALYZE), "--input", str(path), "--out", str(tmp / "out_alias"),
           "--task-md", str(task), "--group", "group", "--target", "value", "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    data = json.loads((tmp / "out_alias" / "result.json").read_text(encoding="utf-8"))
    contract = data.get("contract") or {}
    mapped = [item.get("requested") for item in (contract.get("mapped") or [])]
    record("contract alias: effect_name maps to effect_size_name (not missing)",
           "effect_name" in mapped and "effect_name" not in (contract.get("missing") or []),
           f"mapped={mapped} missing={contract.get('missing')}")
    record("contract completeness is reported separately from analysis status",
           data.get("status") == "complete" and data.get("analysis_status") == "complete"
           and data.get("contract_status") == "complete",
           f"status={data.get('status')} contract={data.get('contract_status')}")


def case_contract_schema_optional(tmp: Path) -> None:
    task = tmp / "task_props.md"
    task.write_text(
        "# Task\n```json\n"
        '{"type":"object","properties":{"case_id":{"type":"string"},'
        '"p_value":{"type":"number"},"effect_size":{"type":"number"},'
        '"optional_note":{"type":"string"}},"required":["case_id","p_value"]}\n```\n',
        encoding="utf-8",
    )
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.05 * i}")
    for i in range(12):
        rows.append(f"B,{12 + 0.06 * i}")
    path = tmp / "props.csv"
    write_csv(path, "\n".join(rows) + "\n")
    cmd = [PY, str(ANALYZE), "--input", str(path), "--out", str(tmp / "out_props"),
           "--task-md", str(task), "--group", "group", "--target", "value", "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    data = json.loads((tmp / "out_props" / "result.json").read_text(encoding="utf-8"))
    contract = data.get("contract") or {}
    required = contract.get("required_fields") or []
    optional = contract.get("optional_fields") or []
    record("JSON-Schema properties are optional; only `required` is mandatory",
           set(required) == {"case_id", "p_value"}
           and "effect_size" in optional and "optional_note" in optional
           and "effect_size" not in (contract.get("missing") or [])
           and "optional_note" not in (contract.get("missing") or []),
           f"required={required} optional={optional}")


def case_contract_missing_separate(tmp: Path) -> None:
    task = tmp / "task_missing.md"
    task.write_text(
        "## 输出契约 output_contract\n"
        "- case_id: 案例编号\n- p_value: 主检验 p 值\n- totally_missing_field: 不存在的字段\n",
        encoding="utf-8",
    )
    rows = ["group,value"]
    for i in range(12):
        rows.append(f"A,{10 + 0.05 * i}")
    for i in range(12):
        rows.append(f"B,{12 + 0.06 * i}")
    path = tmp / "missing_field.csv"
    write_csv(path, "\n".join(rows) + "\n")
    cmd = [PY, str(ANALYZE), "--input", str(path), "--out", str(tmp / "out_missing_field"),
           "--task-md", str(task), "--group", "group", "--target", "value", "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    data = json.loads((tmp / "out_missing_field" / "result.json").read_text(encoding="utf-8"))
    contract = data.get("contract") or {}
    record("a missing contract field sets contract_status=partial but leaves analysis_status=complete",
           data.get("analysis_status") == "complete" and data.get("contract_status") == "partial"
           and "totally_missing_field" in (contract.get("missing") or []),
           f"analysis={data.get('analysis_status')} contract={data.get('contract_status')}")


def case_numeric_class_default(tmp: Path) -> None:
    work = tmp / "wine_auto"
    work.mkdir()
    (work / "case.json").write_text(json.dumps({"case_id": "wine-auto", "files": ["wine_like.csv"]}),
                                    encoding="utf-8")
    (work / "task.md").write_text(
        "# 任务\n比较三种 class_id 的 feature_a 是否有差异。\n\n## 输出契约\n- case_id: 案例编号\n"
        "- p_value: 主检验 p 值\n", encoding="utf-8")
    rows = ["class_id,feature_a,feature_b"]
    for i in range(30):
        cls = i % 3
        rows.append(f"{cls},{10 + cls + i * 0.01:.2f},{20 + cls * 2 + i * 0.02:.2f}")
    (work / "wine_like.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    cmd = [PY, str(ANALYZE), "--out", str(work / "out"), "--seed", "20260101"]
    subprocess.run(cmd, capture_output=True, text=True, cwd=str(work), timeout=300)
    data = json.loads((work / "out" / "result.json").read_text(encoding="utf-8"))
    primary = (data.get("inference") or {}).get("primary") or {}
    record("numeric class named in task.md becomes a default grouping variable",
           primary.get("group") == "class_id" and "class_id" in
           (((data.get("data") or {}).get("variable_types") or {}).get("group_like_used") or []),
           f"group={primary.get('group')} test={data.get('test')}")


def case_no_silent_fallback(tmp: Path) -> None:
    rows = ["group,y,x"]
    for i in range(12):
        rows.append(f"A,5,{1 + i * 0.1:.2f}")
        rows.append(f"B,10,{2 + i * 0.1:.2f}")
    path = tmp / "constant_groups.csv"
    write_csv(path, "\n".join(rows) + "\n")
    code, data = run_analyze(path, tmp / "out_constant", "--group", "group", "--target", "y")
    record("uncomputable group test does not silently fall back to Pearson correlation",
           data.get("test") is None and data.get("p_value") is None,
           f"test={data.get('test')} p={data.get('p_value')}")
    record("v1 legacy p is still exposed separately for comparison",
           data.get("p_value_legacy") is not None and data.get("p_value") is None,
           f"legacy={data.get('p_value_legacy')}")
    record("qa.no_silent_correlation_fallback is True in this case",
           bool((data.get("qa") or {}).get("no_silent_correlation_fallback")))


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
                     case_contract, case_primary_mapping, case_p_zero, case_paired, case_alpha,
                     case_missing_codes, case_duplicate_ids, case_numeric_class_group,
                     case_fisher_primary, case_contract_schema, case_default_discovery,
                     case_sqlite_failure, case_contract_alias, case_contract_schema_optional,
                     case_contract_missing_separate, case_numeric_class_default,
                     case_no_silent_fallback):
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
