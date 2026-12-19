#!/usr/bin/env python3
"""Self-test for rigorous-case-stats v5 (offline, synthetic, no official data)."""
from __future__ import annotations

import csv
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent
PKG = ROOT.parent
sys.path.insert(0, str(ROOT))
from lib import case_adapter as ca  # noqa: E402
from lib import contract_result as cr  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
ENV = dict(os.environ, PYTHONIOENCODING="utf-8")


def check(name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(condition), detail))


def run_cmd(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=ENV, cwd=str(cwd) if cwd else None)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def basic_contract() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["case_id", "status", "p_value", "effect_name"],
        "properties": {
            "case_id": {"type": "string"},
            "status": {"type": "string", "enum": ["ok", "partial", "failed"]},
            "p_value": {"type": "number"},
            "effect_name": {"type": "string"},
        },
    }


def write_case(root: Path, name: str, header: list[str], rows: list[list[Any]],
               case_extra: dict[str, Any] | None = None, contract: dict[str, Any] | None = None,
               contract_file: bool = False) -> Path:
    cdir = root / name
    cdir.mkdir(parents=True, exist_ok=True)
    with open(cdir / "data.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(header); w.writerows(rows)
    case: dict[str, Any] = {"case_id": name, "datasets": [{"path": "data.csv"}]}
    if contract:
        if contract_file:
            write_json(cdir / "output_contract.json", contract)
        else:
            case["output_contract"] = contract
    if case_extra:
        case.update(case_extra)
    write_json(cdir / "case.json", case)
    (cdir / "task.md").write_text(f"# Synthetic self-test case {name}\n", encoding="utf-8")
    return cdir


def prepare(cdir: Path, work: Path) -> tuple[subprocess.CompletedProcess, dict[str, Any]]:
    proc = run_cmd([str(ROOT / "prepare_case.py"), "--input-dir", str(cdir), "--work", str(work)])
    bs = load_json(work / "bootstrap.json") if (work / "bootstrap.json").is_file() else {}
    return proc, bs


def plan_for(bs: dict[str, Any], questions: list[dict[str, Any]], duplicate_policy: str | None = None) -> dict[str, Any]:
    plan = {
        "schema_version": "5.0", "case_id": bs.get("case_id"), "plan_source": "agent",
        "data": {"source_path": (bs.get("data") or {}).get("source_path"),
                 "source_sha256": (bs.get("data") or {}).get("source_sha256"),
                 "table": ((bs.get("data") or {}).get("loader_meta") or {}).get("table"),
                 "header_policy": (bs.get("data") or {}).get("header_policy")},
        "derive": [], "group_order": {}, "multiple_comparison": "none", "contract_values": {},
        "research_questions": questions,
    }
    if duplicate_policy:
        plan["duplicate_policy"] = duplicate_policy
    return plan


def run_case(work: Path, out: Path, plan: dict[str, Any]) -> tuple[subprocess.CompletedProcess, dict[str, Any]]:
    write_json(work / "analysis_plan.json", plan)
    proc = run_cmd([str(ROOT / "run_case.py"), "--work", str(work), "--output", str(out)])
    res = load_json(out / "result.json") if (out / "result.json").is_file() else {}
    return proc, res


def main() -> int:
    # --- contract forms and type-aware/nested mapping (unit) ---
    contracts = [
        ["case_id", "p_value"],
        {"fields": {"case_id": {"type": "string"}, "notes": {"type": "string"}}, "required": ["case_id"], "optional": ["notes"]},
        {"properties": {"case_id": {"type": "string"}, "p_value": {"type": "number"}}},
        json.dumps({"properties": {"case_id": {"type": "string"}}, "required": ["case_id"]}),
        {"required_fields": ["case_id", "p_value"], "optional_fields": ["notes"],
         "properties": {"case_id": {"type": "string"}, "p_value": {"type": "number"}, "notes": {"type": "string"}}},
    ]
    n1 = ca.normalize_contract_obj(contracts[0])
    check("contract list keeps required", n1["required_fields"] == ["case_id", "p_value"])
    n2 = ca.normalize_contract_obj(contracts[1])
    check("contract fields required/optional", n2["required_fields"] == ["case_id"] and "notes" not in n2["required_fields"])
    n3 = ca.normalize_contract_obj(contracts[2])
    check("JSON-Schema properties without required are optional", n3["required_fields"] == [])
    n4 = ca.normalize_contract_obj(contracts[3])
    check("JSON-string contract parses", n4["required_fields"] == ["case_id"])
    n5 = ca.normalize_contract_obj(contracts[4])
    check("required_fields contract parses", n5["required_fields"] == ["case_id", "p_value"] and "notes" in n5["optional_fields"])

    with tempfile.TemporaryDirectory(prefix="stat-selftest-contract-") as tmp:
        tmpdir = Path(tmp)
        md = tmpdir / "output-contract.md"
        md.write_text("| field | type | required | description |\n|---|---|---|---|\n| case_id | string | yes | id |\n| p_value | number | required | p |\n| notes | string | optional | text |\n", encoding="utf-8")
        before_md = md.read_text(encoding="utf-8")
        parsed_md = ca.normalize_contract_obj(ca.parse_explicit_contract_file(str(md)))
        check("Markdown contract table parses required/optional",
              parsed_md["required_fields"] == ["case_id", "p_value"] and "notes" in parsed_md["optional_fields"],
              f"required={parsed_md['required_fields']} optional={parsed_md['optional_fields']}")
        noext = tmpdir / "output-contract"
        noext.write_text(before_md, encoding="utf-8")
        parsed_noext = ca.normalize_contract_obj(ca.parse_explicit_contract_file(str(noext)))
        check("no-extension contract file parses", parsed_noext["required_fields"] == ["case_id", "p_value"])

        nested_contract = {
            "type": "object",
            "required": ["case_id", "primary_result"],
            "properties": {
                "case_id": {"type": "string"},
                "primary_result": {
                    "type": "object", "required": ["p_value", "ci_low"],
                    "properties": {"p_value": {"type": "number"}, "ci_low": {"type": "number"}},
                },
            },
        }
        base = {"case_id": "unit", "status": "partial", "analysis_status": "complete",
                "verification_status": "pending", "n_rows": 12, "primary_result": {
                    "p_raw": 0.01, "effect_size": {"name": "x", "value": 0.4, "ci95": [0.1, 0.9]}}}
        filled = cr.fill_contract(base, ca.normalize_contract_obj(nested_contract), {}, verification_status="pending")
        pr = filled.get("primary_result") or {}
        check("nested required schema adaptation",
              pr.get("p_value") == 0.01 and pr.get("ci_low") == 0.1 and not
              (filled.get("contract_report") or {}).get("missing_required_nested"),
              f"primary={pr}")

        cn_base = {"case_id": "unit", "status": "partial", "analysis_status": "complete",
                   "n_rows": 12, "primary_result": {
                       "p_raw": 0.02, "method": "welch_anova",
                       "effect_size": {"name": "eta squared", "value": 0.3, "ci95": [0.2, 0.4]}}}
        cn_contract = ca.normalize_contract_obj({
            "type": "object", "required": ["案例编号", "状态", "P值", "效应量"],
            "properties": {"案例编号": {"type": "string"}, "状态": {"type": "string", "enum": ["ok", "partial", "failed"]},
                           "P值": {"type": "number"}, "效应量": {"type": "string"}},
        })
        cn = cr.fill_contract(cn_base, cn_contract, {}, verification_status="pending")
        check("Chinese contract mapping and type-aware effect label",
              cn.get("P值") == 0.02 and cn.get("效应量") == "eta squared", f"P值={cn.get('P值')} 效应量={cn.get('效应量')}")

        # header / no-header raw loading
        data = tmpdir / "raw.data"
        data.write_text("1,10\n0,11\n1,12\n0,13\n1,14\n0,15\n", encoding="utf-8")
        nohead = ca.load_any_source(str(data))
        check("headerless .data preserves rows", nohead.get("header_policy") == "no_header" and len(nohead.get("frame")) == 6,
              f"policy={nohead.get('header_policy')} n={len(nohead.get('frame'))}")
        header_csv = tmpdir / "head.csv"
        header_csv.write_text("group,value\nA,1\nB,2\nA,3\n", encoding="utf-8")
        head = ca.load_any_source(str(header_csv), header_policy="header")
        check("header CSV loads names/values", list(head["frame"].columns) == ["group", "value"] and len(head["frame"]) == 3)

        # SQLite selection: a large notes table must not win
        sqldir = tmpdir / "sqlcase"; sqldir.mkdir()
        db = sqldir / "case.db"
        conn = sqlite3.connect(db)
        try:
            conn.execute("CREATE TABLE notes (id INTEGER, text TEXT)")
            conn.executemany("INSERT INTO notes (id,text) VALUES (?,?)", [(i, f"note {i}") for i in range(300)])
            conn.execute('CREATE TABLE observations ("group" TEXT, value REAL)')
            conn.executemany('INSERT INTO observations ("group",value) VALUES (?,?)',
                             [(g, float(v)) for g, v in [("A", 1), ("A", 2), ("A", 3), ("B", 4), ("B", 5), ("B", 6)]])
            conn.commit()
        finally:
            conn.close()
        write_json(sqldir / "case.json", {"case_id": "sqlcase", "datasets": [{"path": "case.db"}]})
        (sqldir / "task.md").write_text("Compare value by group.\n", encoding="utf-8")
        ctx = ca.build_context(str(sqldir))
        sels = (ctx.get("selected") or {}).get("sqlite_table_selection") or {}
        check("SQLite notes table is skipped", sels.get("selected") == "observations" and
              len(((ctx.get("selected") or {}).get("frame"))) == 6, f"selection={sels}")

        # explicit missing code from case metadata
        missdir = write_case(tmpdir, "missing", ["group", "value"],
                             [["A", 1], ["A", -99], ["A", 3], ["B", 2], ["B", 4], ["B", 5]],
                             case_extra={"missing_codes": [-99]}, contract=basic_contract())
        miss_ctx = ca.build_context(str(missdir))
        miss_frame = (miss_ctx.get("selected") or {}).get("frame")
        miss_codes = ((miss_ctx.get("dictionary") or {}).get("missing_codes") or [])
        check("case missing code is applied and declared",
              -99 in miss_codes and miss_frame is not None and int(miss_frame["value"].isna().sum()) == 1,
              f"codes={miss_codes} na={None if miss_frame is None else int(miss_frame['value'].isna().sum())}")

        # end-to-end demo through prepare -> plan -> run -> independent verification
        demo_in = PKG / "examples" / "minimal_demo" / "input"
        demo_plan = load_json(PKG / "examples" / "minimal_demo" / "plan.json")
        work = tmpdir / "demo_work"; out = tmpdir / "demo_out"
        proc = run_cmd([str(ROOT / "prepare_case.py"), "--input-dir", str(demo_in), "--work", str(work)])
        demobs = load_json(work / "bootstrap.json") if (work / "bootstrap.json").is_file() else {}
        check("demo prepare succeeds", proc.returncode == 0 and demobs.get("case_id") == "demo-synthetic",
              proc.stderr[-300:])
        write_json(work / "analysis_plan.json", demo_plan)
        proc = run_cmd([str(ROOT / "run_case.py"), "--work", str(work), "--output", str(out)])
        demo_res = load_json(out / "result.json") if (out / "result.json").is_file() else {}
        check("demo end-to-end verified and contract complete",
              proc.returncode == 0 and demo_res.get("verification_status") == "passed" and
              demo_res.get("contract_status") == "complete" and demo_res.get("sample_size") == 16,
              f"status={demo_res.get('status')} verify={demo_res.get('verification_status')} "
              f"contract={demo_res.get('contract_status')} n={demo_res.get('sample_size')}")

        # no-method block
        nomethod_work = tmpdir / "nomethod_work"; nomethod_out = tmpdir / "nomethod_out"
        shutil.copytree(work, nomethod_work)
        plan2 = load_json(nomethod_work / "analysis_plan.json")
        for q in plan2.get("research_questions") or []:
            q["method"] = None
        write_json(nomethod_work / "analysis_plan.json", plan2)
        proc = run_cmd([str(ROOT / "run_case.py"), "--work", str(nomethod_work), "--output", str(nomethod_out)])
        nomethod_res = load_json(nomethod_out / "result.json") if (nomethod_out / "result.json").is_file() else {}
        check("missing method blocks the question",
              proc.returncode == 0 and any(r.get("status") == "blocked" for r in nomethod_res.get("analysis_results") or []) and
              nomethod_res.get("verification_status") != "passed",
              f"analysis={nomethod_res.get('analysis_status')} verify={nomethod_res.get('verification_status')}")

        # tamper detection
        tamper_out = tmpdir / "tamper_out"
        shutil.copytree(out, tamper_out)
        tamper = load_json(tamper_out / "result.json")
        tamper["analysis_results"][0]["p_raw"] = float(tamper["analysis_results"][0]["p_raw"]) + 0.01
        tamper["primary_result"]["p_raw"] = tamper["analysis_results"][0]["p_raw"]
        tamper["p_value"] = tamper["analysis_results"][0]["p_raw"]
        write_json(tamper_out / "result.json", tamper)
        verify_proc = run_cmd([str(ROOT / "verify_output.py"), "--work", str(work), "--output", str(tamper_out)])
        tamper_res = load_json(tamper_out / "result.json")
        check("tampered p-value is rejected",
              verify_proc.returncode == 1 and tamper_res.get("verification_status") == "failed",
              f"rc={verify_proc.returncode} verify={tamper_res.get('verification_status')}")

        # synthetic headerless end-to-end with a fallback chain
        fb_dir = tmpdir / "fallback_case"; fb_dir.mkdir()
        with open(fb_dir / "data.data", "w", encoding="utf-8") as fh:
            # headerless numeric file: col_1 = group code, col_2 = outcome
            rows = [("0", 0) for _ in range(7)] + [("0", 100)] + [("1", v) for v in (4, 5, 6, 7, 8, 9, 10, 11)]
            for g, v in rows:
                fh.write(f"{g},{v}\n")
        write_json(fb_dir / "case.json", {"case_id": "selftest-fallback", "datasets": [{"path": "data.data"}],
                                          "output_contract": basic_contract()})
        (fb_dir / "task.md").write_text("Compare groups (binary-coded) on outcome; predeclare fallbacks.\n", encoding="utf-8")
        fb_work = tmpdir / "fb_work"; fb_out = tmpdir / "fb_out"
        proc, fb_bs = prepare(fb_dir, fb_work)
        if fb_bs:
            cols = [c["name"] for c in (fb_bs.get("data") or {}).get("columns", [])]
            if len(cols) >= 2:
                fb_plan = plan_for(fb_bs, [{
                    "id": "RQ1", "role": "primary", "type": "group_compare", "outcome": cols[1], "group": cols[0],
                    "method": "student_t", "fallbacks": [
                        {"condition": "variance_not_equal", "method": "welch_t"},
                        {"condition": "normality_not_met", "method": "mann_whitney_u"}],
                    "alpha": 0.05, "ci_level": 0.95, "posthoc": "none",
                    "duplicate_policy": "preserve_and_report", "missing_policy": "complete_case"}])
                proc, fb_res = run_case(fb_work, fb_out, fb_plan)
                fb_rq = (fb_res.get("analysis_results") or [{}])[0]
                check("headerless end-to-end with predeclared fallback",
                      fb_res.get("verification_status") == "passed" and fb_rq.get("method") in ("student_t", "welch_t", "mann_whitney_u"),
                      f"method={fb_rq.get('method')} verify={fb_res.get('verification_status')}")
        else:
            check("headerless end-to-end with predeclared fallback", False, "prepare failed")

        # SQLite end-to-end (notes table + observations)
        sqlwrite = tmpdir / "sqlend"; sqlwrite.mkdir()
        db2 = sqlwrite / "data.db"
        conn = sqlite3.connect(db2)
        try:
            conn.execute("CREATE TABLE notes (id INTEGER, text TEXT)")
            conn.executemany("INSERT INTO notes (id,text) VALUES (?,?)", [(i, f"note {i}") for i in range(300)])
            conn.execute('CREATE TABLE observations ("group" TEXT, value REAL)')
            conn.executemany('INSERT INTO observations ("group",value) VALUES (?,?)',
                             [(g, float(v)) for g, v in [("A", 1), ("A", 2), ("A", 3), ("B", 4), ("B", 5), ("B", 6)]])
            conn.commit()
        finally:
            conn.close()
        write_json(sqlwrite / "case.json", {"case_id": "selftest-sqlite", "datasets": [{"path": "data.db"}],
                                            "output_contract": basic_contract()})
        (sqlwrite / "task.md").write_text("Compare value between groups in the observations table.\n", encoding="utf-8")
        sql_work = tmpdir / "sql_work"; sql_out = tmpdir / "sql_out"
        proc, sql_bs = prepare(sqlwrite, sql_work)
        if sql_bs:
            sql_plan = plan_for(sql_bs, [{
                "id": "RQ1", "role": "primary", "type": "group_compare", "outcome": "value", "group": "group",
                "method": "mann_whitney_u", "fallbacks": [], "alpha": 0.05, "ci_level": 0.95, "posthoc": "none",
                "duplicate_policy": "preserve_and_report", "missing_policy": "complete_case"}])
            proc, sql_res = run_case(sql_work, sql_out, sql_plan)
            check("SQLite end-to-end selects observations and verifies",
                  sql_res.get("n_rows") == 6 and sql_res.get("verification_status") == "passed" and
                  (sql_res.get("table_selection") or {}).get("selected") == "observations",
                  f"n={sql_res.get('n_rows')} verify={sql_res.get('verification_status')} table={sql_res.get('table_selection')}")
        else:
            check("SQLite end-to-end selects observations and verifies", False, "prepare failed")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"SELFTEST {'PASS' if passed == len(RESULTS) else 'FAIL'}: {passed}/{len(RESULTS)} checks")
    for name, ok, detail in RESULTS:
        if not ok:
            print(f"FAIL {name}: {detail}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
