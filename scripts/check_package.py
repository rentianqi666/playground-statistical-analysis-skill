#!/usr/bin/env python3
"""Check a submission directory against the text-only resource contract.

Rules covered (from the challenge statement):
- only UTF-8 text files; no pdf/docx/pptx/png/zip binaries;
- at most 50 files, 500 KB each, 2 MB total;
- no symlinks;
- SKILL.md exists with a name/description YAML frontmatter;
- no API keys / tokens / absolute personal paths in the submitted text;
- every file path referenced in SKILL.md exists (runtime outputs are exempt).

Usage: python scripts/check_package.py --dir <submission-dir>
Exit code 0 when every rule passes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

BINARY_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".png", ".jpg",
    ".jpeg", ".gif", ".zip", ".tar", ".gz", ".bin", ".npy", ".npz", ".parquet",
}
SECRET_PATTERNS = [
    re.compile(r"asp_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{20,}"),
    re.compile(r"(?i)sk-[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(api[_-]?key|token|password)\s*[:=]\s*['\"][A-Za-z0-9._+/=-]{16,}['\"]"),
    re.compile(r"\bghp_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
]
ABS_PATH_PATTERNS = [
    re.compile(r"[A-Za-z]:\\Users\\[^\\\s]+"),
    re.compile(r"/home/[A-Za-z0-9_.-]+/"),
    re.compile(r"/Users/[A-Za-z0-9_.-]+/"),
]
# Files the skill writes at run time; they are outputs, not package resources.
RUNTIME_OUTPUTS = {
    "result.json", "cleaned_data.csv", "descriptive.csv", "inference.csv",
    "cleaning_log.json", "run_meta.json", "report.md", "logs/run.log",
    "figures/index.json",
}


def _skip_dir(name: str) -> bool:
    return name in {"__pycache__", ".git", "node_modules", ".venv", "venv"} or name.startswith(".")


def check_dir(root: str) -> dict:
    root = os.path.abspath(root)
    report: dict = {"dir": root, "files": [], "errors": [], "warnings": [], "limits": {}}
    if not os.path.isdir(root):
        report["errors"].append(f"not a directory: {root}")
        return report

    files: list[dict] = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not _skip_dir(d)]
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace("\\", "/")
            if os.path.islink(path):
                report["errors"].append(f"symlink not allowed: {rel}")
                continue
            size = os.path.getsize(path)
            total += size
            extension = os.path.splitext(name)[1].lower()
            entry = {"path": rel, "bytes": size, "extension": extension}
            if extension in BINARY_EXTENSIONS:
                report["errors"].append(f"binary file not allowed: {rel}")
            if size > 500 * 1024:
                report["errors"].append(f"file over 500 KB: {rel} ({size} bytes)")
            try:
                text = open(path, "r", encoding="utf-8").read()
            except UnicodeDecodeError:
                report["errors"].append(f"not valid UTF-8 text: {rel}")
                text = ""
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    report["errors"].append(f"possible credential in {rel}")
                    break
            for pattern in ABS_PATH_PATTERNS:
                if pattern.search(text):
                    report["warnings"].append(f"absolute personal path in {rel}")
                    break
            files.append(entry)
        for directory in dirnames:
            full = os.path.join(dirpath, directory)
            if os.path.islink(full):
                report["errors"].append(f"symlink directory not allowed: {os.path.relpath(full, root)}")

    files.sort(key=lambda item: item["path"])
    report["files"] = files
    report["limits"] = {"file_count": len(files), "total_bytes": total,
                        "max_file_bytes": max((f["bytes"] for f in files), default=0)}
    if len(files) > 50:
        report["errors"].append(f"more than 50 files: {len(files)}")
    if total > 2 * 1024 * 1024:
        report["errors"].append(f"total size over 2 MB: {total} bytes")

    skill_path = os.path.join(root, "SKILL.md")
    if not os.path.isfile(skill_path):
        report["errors"].append("SKILL.md missing")
    else:
        skill = open(skill_path, "r", encoding="utf-8").read()
        front = re.match(r"^---\r?\n(.*?)\r?\n---", skill, re.S)
        if not front:
            report["errors"].append("SKILL.md has no YAML frontmatter")
        else:
            body = front.group(1)
            for key in ("name", "description"):
                if not re.search(rf"^{key}\s*:", body, re.M):
                    report["errors"].append(f"SKILL.md frontmatter missing '{key}'")
        referenced = set(re.findall(r"`((?:references|scripts|examples|tests)/[^`\s]+)`", skill))
        referenced |= set(re.findall(r"`([A-Za-z0-9_.\-]+\.(?:md|py|json|csv|txt))`", skill))
        for ref in sorted(referenced):
            ref = ref.rstrip("/")
            if ref in RUNTIME_OUTPUTS:
                continue
            path = os.path.join(root, ref)
            if not os.path.exists(path):
                report["warnings"].append(f"SKILL.md references a missing file: {ref}")

    report["ok"] = not report["errors"]
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = check_dir(args.dir)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"dir: {report['dir']}")
        print(f"files: {report['limits']['file_count']}, total: {report['limits']['total_bytes']} bytes")
        print(f"errors: {len(report['errors'])}, warnings: {len(report['warnings'])}")
        for error in report["errors"]:
            print(f"  [ERROR] {error}")
        for warning in report["warnings"]:
            print(f"  [WARN] {warning}")
        print("OK" if report["ok"] else "FAILED")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
