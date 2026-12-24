"""Separate diagnostic. Run the physical grid and nested sweeps against edits 230–232."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from plant_bugs import BUGS


def main():
    root = Path(__file__).resolve().parent
    suite = "tests.stage_f_v020_checks.PhysicalAttribution."
    for index, test in [(230, "test_eight_placements"), (231, "test_72_settings"),
                        (232, "test_eight_placements")]:
        name, module, old, new = BUGS[index]
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "candidate"
            shutil.copytree(root, copy, ignore=shutil.ignore_patterns("__pycache__"))
            target = copy / "stage_f" / module
            source = target.read_text()
            if source.count(old) != 1:
                raise SystemExit(f"failed to plant edit {index}")
            target.write_text(source.replace(old, new))
            proc = subprocess.run([sys.executable, "-B", "-m", "unittest", suite + test],
                                  cwd=copy, env=dict(os.environ, PYTHONPATH="."),
                                  capture_output=True, text=True)
            msg = proc.stdout + proc.stderr
            if proc.returncode != 1 or "AssertionError" not in msg or "ERROR:" in msg or "errors=" in msg:
                raise SystemExit(msg[-1000:])
            print(index, name, test, msg.strip().splitlines()[-1])
    print("All three physical attribution edits produced assertion failures.")


if __name__ == "__main__":
    main()
