"""Run offline project checks: Python compile/tests, JSON validation and JS syntax."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(command, description):
    print("--- " + description, flush=True)
    subprocess.run(command, cwd=str(ROOT), check=True)


def validate_json():
    print("--- JSON validation", flush=True)
    count = 0
    for path in sorted(ROOT.rglob("*.json")):
        if any(part in (".git", "dist", "captures", "__pycache__") for part in path.parts):
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SystemExit("invalid JSON %s: %s" % (path.relative_to(ROOT), exc))
        count += 1
    print("validated", count, "JSON files")


def check_javascript():
    node = shutil.which("node")
    if not node:
        print("--- JS syntax: node not found, skipped")
        return 0
    print("--- JS syntax", flush=True)
    count = 0
    for path in sorted(ROOT.rglob("*.js")):
        if any(part in (".git", "dist", "captures", "node_modules") for part in path.parts):
            continue
        subprocess.run([node, "--check", str(path)], cwd=str(ROOT), check=True)
        count += 1
    print("checked", count, "JS files")


def check_node_tests():
    node = shutil.which("node")
    if not node:
        print("--- Node tests: node not found, skipped")
        return 0
    print("--- Node tests", flush=True)
    count = 0
    for path in sorted((ROOT / "tests" / "node").glob("*.test.js")):
        subprocess.run([node, str(path)], cwd=str(ROOT), check=True)
        count += 1
    print("passed", count, "Node tests")


def main():
    run([sys.executable, "-m", "compileall", "-q", "packages", "tests", "tools"], "Python compileall")
    run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests/python", "-p", "test_*.py", "-v"],
        "Python unit tests",
    )
    check_node_tests()
    validate_json()
    check_javascript()
    print("PASS: offline checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
