"""Run the planted-bug sweep, or a slice of it, and write one CSV row per edit.

Usage, from the package root:
    PYTHONPATH=. python3 -B mutation_csv.py out.csv [first [last]]

Each edit is planted in a fresh temporary copy and faces tests/mutation_run.py unchanged. The exit code is 1
if any edit survives, cannot be planted, or breaks the test driver itself. Columns match
evidence/stage_f_v024_mutations.csv, so slices run separately can be concatenated.
"""
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from plant_bugs import BUGS, SRC


def run(index):
    name, module, old, new = BUGS[index]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "package"
        shutil.copytree(SRC, copy, ignore=shutil.ignore_patterns("__pycache__"))
        target = copy / "stage_f" / module
        text = target.read_text()
        if text.count(old) != 1:
            return [index, module, name, "", "could not be planted", ""]
        target.write_text(text.replace(old, new))
        done = subprocess.run([sys.executable, "-B", "-m", "tests.mutation_run"], cwd=copy,
                              env={**os.environ, "PYTHONPATH": "."}, capture_output=True, text=True)
    lines = (done.stdout + done.stderr).splitlines()
    marker = next((l.removeprefix("DETECTED ") for l in lines if l.startswith("DETECTED ")), "")
    detail = next((l.removeprefix("STOP_DETAIL ") for l in lines if l.startswith("STOP_DETAIL ")), "")
    if done.returncode == 1 and marker:
        outcome = detail.split(":")[0].split()[0].split(".")[-1] if detail else "assertion"
        return [index, module, name, marker.removesuffix(" (stopped with an error)"), outcome, detail]
    if done.returncode:
        return [index, module, name, "", "test infrastructure failed", " ".join(lines[-2:])[:220]]
    return [index, module, name, "", "survived", ""]


def main():
    if not __debug__:
        raise SystemExit("assertions must be enabled")
    out = Path(sys.argv[1])
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    last = int(sys.argv[3]) if len(sys.argv) > 3 else len(BUGS) - 1
    bad = 0
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        if first == 0:
            w.writerow(["id", "module", "mutation", "first_detection", "outcome", "detail"])
        for index in range(first, last + 1):
            row = run(index)
            bad += row[4] in ("survived", "could not be planted", "test infrastructure failed")
            w.writerow(row)
            fh.flush()
            print(*row[:5], sep=" | ", flush=True)
    print(f"{last - first + 1 - bad}/{last - first + 1} detected")
    return bad


if __name__ == "__main__":
    sys.exit(bool(main()))
