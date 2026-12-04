#!/usr/bin/env python3
"""Fail when moon check reports compiler warnings or errors."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    result = subprocess.run(
        ["moon", "check", "--target", "js", "--output-json", "--diagnostic-limit", "500"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    diagnostics = []
    for line in result.stdout.splitlines():
        try:
            item = json.loads(line)
        except Exception:
            continue
        if item.get("level") in ("warning", "error"):
            diagnostics.append(item)
    for item in diagnostics:
        print("{}:{}: {}: {}".format(
            item.get("path"), item.get("loc"), item.get("level"), item.get("message")
        ))
    if diagnostics or result.returncode != 0:
        print("moon check reported {} diagnostic(s); stderr:\n{}".format(
            len(diagnostics), result.stderr
        ), file=sys.stderr)
        raise SystemExit(1)
    print("moon check: 0 compiler warnings and 0 errors")


if __name__ == "__main__":
    main()
