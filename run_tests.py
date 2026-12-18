"""Run each test module with a clean in-memory database and isolated singletons."""

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    passed = 0
    failures = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        env = dict(
            os.environ,
            PYTHONPATH=str(ROOT),
            PYTHONUTF8="1",
            PYTHONOPTIMIZE="0",
            JWT_SECRET_KEY=secrets.token_hex(32),
            DATABASE_URL="sqlite:///:memory:",
            R3_LIVE="0",
        )
        result = subprocess.run(
            [sys.executable, "-B", str(path)],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
        )
        match = re.search(r"Ran (\d+) tests?", result.stdout)
        if result.returncode or not match or not int(match[1]):
            failures.append(path.name)
            print("FAIL", path.name, result.stdout, flush=True)
            continue
        count = int(match[1])
        print(f"PASS  {path.name} ({count})", flush=True)
        passed += count
    print(f"{passed} checks passed, {len(failures)} modules failed.")
    return int(bool(failures) or not passed)


if __name__ == "__main__":
    sys.exit(main())
