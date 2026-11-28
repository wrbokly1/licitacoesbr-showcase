"""Runs every test_*.py in this folder as a script and exits non-zero if any fails."""
import subprocess
import sys
from pathlib import Path

failed = []
for test in sorted(Path(__file__).parent.glob("test_*.py")):
    result = subprocess.run([sys.executable, "-X", "utf8", str(test)], capture_output=True, text=True, encoding="utf-8")
    print(f"{'PASS' if result.returncode == 0 else 'FAIL'}  {test.name}")
    if result.returncode != 0:
        failed.append(test.name)
        print(result.stdout[-2000:], result.stderr[-2000:], sep="\n")

print(f"\n{len(failed)} failed" if failed else "\nAll tests passed")
sys.exit(1 if failed else 0)
