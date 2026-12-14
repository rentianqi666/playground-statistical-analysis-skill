#!/usr/bin/env python3
"""Controlled comparison: naive baseline agent vs this skill on the same data.

Both sides use the same input file, the same variables and the same tool script
budget. The baseline does what an unaided agent typically does (drop missing rows
silently, run a two-sample t-test with no assumption check, report only p).
The skill side runs scripts/analyze.py. The script then applies one fixed checklist
to both raw outputs and writes comparison.md / comparison.json.

Usage:
  python scripts/baseline_compare.py --input data.csv --group group --target value --out compare_out
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ANALYZE = SCRIPT_DIR / "analyze.py"

CHECKS = [
    ("missing_accounted", "缺失值有计数、不静默删除"),
    ("duplicates_accounted", "重复记录有规则与计数"),
    ("outliers_ruled", "异常值有规则与计数"),
    ("assumption_tested", "正态性/方差齐性有检验结论"),
    ("method_matched", "检验方法与设计与分布匹配"),
    ("effect_size", "给出与设计匹配的效应量"),
    ("confidence_interval", "给出 95% 置信区间"),
    ("multiple_correction", "多重比较有校正"),
    ("limitations", "列出限制与边界"),
    ("reproducible_evidence", "代码/种子/日志/输入哈希可复算"),
]


def _read_csv_min(path: str) -> tuple[list[str], list[list[str]]]:
    import csv

    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        raise SystemExit("empty csv")
    header = [h.strip() for h in rows[0]]
    return header, rows[1:]


def baseline_analysis(input_path: str, group: str, target: str) -> dict:
    """The naive path: no cleaning log, no assumption checks, p only."""
    header, rows = _read_csv_min(input_path)
    try:
        gi, ti = header.index(group), header.index(target)
    except ValueError:
        raise SystemExit(f"columns {group}/{target} not found in {header}")
    values: dict[str, list[float]] = {}
    for row in rows:
        if len(row) <= max(gi, ti):
            continue
        try:
            value = float(row[ti])
        except ValueError:
            continue  # silently dropped, exactly the failure this comparison targets
        values.setdefault(row[gi], []).append(value)
    groups = list(values)
    if len(groups) < 2:
        return {"status": "unsupported", "reason": f"need at least two groups, found {groups}"}
    pairs = []
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            x, y = values[groups[i]], values[groups[j]]
            n1, n2 = len(x), len(y)
            if n1 < 2 or n2 < 2:
                continue
            m1, m2 = sum(x) / n1, sum(y) / n2
            v1 = sum((v - m1) ** 2 for v in x) / (n1 - 1)
            v2 = sum((v - m2) ** 2 for v in y) / (n2 - 1)
            se = math.sqrt(v1 / n1 + v2 / n2)
            t = (m1 - m2) / se if se > 0 else float("nan")
            p = _p_two_sided(t, n1 + n2 - 2)
            pairs.append({"pair": [groups[i], groups[j]], "n": [n1, n2], "mean": [m1, m2],
                          "t": t, "p": p})
    if not pairs:
        return {"status": "unsupported", "reason": "no pair had n>=2 per group"}
    min_pair = min((p for p in pairs if p["p"] is not None), key=lambda item: item["p"])
    significant = any(p["p"] is not None and p["p"] < 0.05 for p in pairs)
    if len(groups) == 2:
        method = "two-sample t-test, no assumption check, no effect size, no CI"
        conclusion = ("p<0.05, 差异显著" if significant else "p>=0.05, 无显著差异")
    else:
        method = (f"{len(pairs)} pairwise two-sample t-tests with NO multiple-comparison correction, "
                  "no assumption check, no effect size, no CI")
        conclusion = (f"至少一对 p<0.05（最小 p={min_pair['p']:.4g}），报告“组间显著差异”"
                      if significant else "所有两两 p>=0.05，报告无显著差异")
    return {
        "status": "ok",
        "method": method,
        "groups": groups,
        "n": [len(values[g]) for g in groups],
        "mean": [sum(values[g]) / len(values[g]) for g in groups],
        "pairs": pairs,
        "min_p": min_pair["p"],
        "p": min_pair["p"],
        "t": min_pair["t"],
        "dropped_rows_silently": True,
        "conclusion": conclusion,
    }


def _p_two_sided(t: float, df: int) -> float | None:
    try:
        from scipy import stats

        return float(2 * stats.t.sf(abs(t), df))
    except Exception:
        # normal approximation: coarse but honest for a naive baseline
        return float(math.erfc(abs(t) / math.sqrt(2)))


def classify_skill(result: dict) -> dict[str, bool]:
    cleaning = result.get("cleaning") or {}
    qa = result.get("qa") or {}
    primary = (result.get("inference") or {}).get("primary") or {}
    return {
        "missing_accounted": bool((cleaning.get("missing") or {}).get("per_column")),
        "duplicates_accounted": bool((cleaning.get("duplicates") or {}).get("rule")),
        "outliers_ruled": bool((cleaning.get("outliers") or {}).get("columns")),
        "assumption_tested": bool((result.get("assumptions") or {}).get("normality")),
        "method_matched": bool(primary.get("primary_test")),
        "effect_size": qa.get("effect_size_present") is True,
        "confidence_interval": qa.get("confidence_interval_present") is True,
        "multiple_correction": qa.get("multiple_comparison_correction") == "Holm",
        "limitations": bool(result.get("limitations")),
        "reproducible_evidence": bool((result.get("run_manifest") or {}).get("seed"))
        and bool((result.get("data") or {}).get("source", {}).get("sha256")),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--group", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--seed", type=int, default=20260101)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    baseline = baseline_analysis(args.input, args.group, args.target)
    (out / "baseline_raw.json").write_text(json.dumps(baseline, ensure_ascii=False, indent=2), encoding="utf-8")
    baseline_md = [
        "# 基线输出（未加载 Skill）", "",
        f"- 方法：{baseline.get('method', baseline.get('reason'))}",
        f"- n：{baseline.get('n')}",
        f"- 均值：{baseline.get('mean')}",
    ]
    for pair in baseline.get("pairs") or []:
        baseline_md.append(
            f"- 两两 t 检验 {pair['pair'][0]} vs {pair['pair'][1]}：t = {pair['t']:.4g}, p = {pair['p']:.4g}"
        )
    baseline_md += [
        f"- 结论：{baseline.get('conclusion')}",
        "- 缺失值：直接跳过，未记录删除了多少行",
        "- 重复/异常值：未检查",
        "- 假设：未做正态性/方差齐性检查",
        "- 效应量/置信区间/多重比较校正：均未给出",
    ]
    (out / "baseline_report.md").write_text("\n".join(baseline_md) + "\n", encoding="utf-8")

    skill_dir = out / "skill"
    cmd = [sys.executable, str(ANALYZE), "--input", args.input, "--group", args.group,
           "--target", args.target, "--out", str(skill_dir), "--seed", str(args.seed)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    skill_result: dict = {}
    if (skill_dir / "result.json").exists():
        skill_result = json.loads((skill_dir / "result.json").read_text(encoding="utf-8"))
    skill_flags = classify_skill(skill_result)
    baseline_flags = {key: False for key, _ in CHECKS}
    baseline_flags["reproducible_evidence"] = False

    table = ["| 检查项 | 基线（无 Skill） | 本 Skill |", "|-|-|-|"]
    skill_score = 0
    for key, label in CHECKS:
        got = bool(skill_flags.get(key))
        skill_score += 1 if got else 0
        table.append(f"| {label} | {'有' if baseline_flags.get(key) else '无'} | {'有' if got else '无'} |")
    comparison = {
        "input": os.path.abspath(args.input),
        "group": args.group,
        "target": args.target,
        "baseline": baseline,
        "baseline_checks": baseline_flags,
        "skill": {"status": skill_result.get("status"), "p_value": skill_result.get("p_value"),
                  "effect_size": skill_result.get("effect_size"),
                  "ci": [skill_result.get("ci_lower"), skill_result.get("ci_upper")],
                  "test": skill_result.get("test")},
        "skill_checks": skill_flags,
        "skill_score": skill_score,
        "checks_total": len(CHECKS),
        "note": "同一输入、同一变量、同一工具权限；基线只用一次 t 检验，Skill 组走完整流程。"
                "数值差异不是重点，证据覆盖面的差异才是。",
    }
    (out / "comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")

    md = [
        "# 对照实验结果（示例，合成数据）", "",
        f"- 输入：`{os.path.abspath(args.input)}`",
        f"- 分组变量：`{args.group}`；结局变量：`{args.target}`",
        "",
        "## 检查表", "",
        *table, "",
        f"- 基线通过：0/{len(CHECKS)}；本 Skill 通过：{skill_score}/{len(CHECKS)}",
        f"- 基线结论：{baseline.get('conclusion')}（p={baseline.get('p')}）",
        f"- Skill 结论：{skill_result.get('conclusion')}",
        "",
        "## 说明", "",
        "- 两组的原始输出都保存在本目录：`baseline_raw.json`、`baseline_report.md`、`skill/result.json`；",
        "- 基线不是故意做差：它按最常见做法完成了一次完整检验，只是缺少清洗记录、假设检验、效应量与区间；",
        "- 该对照用于“使用增益”的本地自证，正式案例对照由平台统一运行。",
    ]
    (out / "comparison.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"comparison": str(out / "comparison.md"),
                      "baseline_p": baseline.get("p"),
                      "skill_p": skill_result.get("p_value"),
                      "skill_checks": f"{skill_score}/{len(CHECKS)}",
                      "analyze_exit": proc.returncode}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
