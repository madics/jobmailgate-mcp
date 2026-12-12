"""Run the offline pre-commit gate, keeping verbose logs outside the checkout."""

import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    logs = Path(tempfile.mkdtemp(prefix="jobmailgate-checks-"))
    checks = [
        ("lint", ["-m", "ruff", "check", "."]),
        ("format", ["-m", "ruff", "format", "--check", "."]),
        ("types", ["-m", "mypy"]),
        ("tests", ["-m", "coverage", "run", "-m", "unittest", "discover", "-s", "tests"]),
        ("coverage", ["-m", "coverage", "report"]),
        ("repository", ["scripts/check_repository.py"]),
        ("build", ["-m", "build", "--no-isolation"]),
    ]
    print(f"Logs: {logs}", flush=True)
    for name, args in checks:
        with (logs / f"{name}.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(
                [sys.executable, *args], cwd=root, stdout=log, stderr=subprocess.STDOUT
            )
        print(f"{name}: {'PASS' if result.returncode == 0 else 'FAIL'}", flush=True)
        if result.returncode:
            print((logs / f"{name}.log").read_text(encoding="utf-8")[-12000:])
            return result.returncode
        if name in ("tests", "coverage"):
            lines = (logs / f"{name}.log").read_text(encoding="utf-8").splitlines()
            print("\n".join(lines[-4:]), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
