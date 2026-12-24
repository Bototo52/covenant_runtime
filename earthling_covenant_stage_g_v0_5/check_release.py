"""Verify an extracted v0.24.4 tree. Optional positional argument is the original v0.24.3 ZIP."""
import argparse
import os
import tempfile
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
BASELINE = "2462962fd15571c28ce3e21a0006aef9c9304430362236a81e1d3f215c1aa7fd"
BASELINE_SIZE = 2137982
PREFIX = "earthling_covenant_stage_f_v0_24_3/"
BEFORE = "active_rest = [(n, use) for n, use in active if n not in split]"
AFTER = "active_rest = [] if split else [(n, use) for n, use in active if n not in split]"
# Files that differ from v0.24.3. Every other v0.24.3 file must be byte-identical.
CHANGED = {"README.md", "SHA256SUMS.txt", "Stage_F_Gate_v1_3_Amendment_6.md", "stage_f/orders.py",
           "stage_f/ledger.py", "tests/stage_f_v021_checks.py", "plant_bugs.py",
           "check_amendment6_mutations.py", "check_release.py", "check_v0243.py"}
ADDED = {"RELEASE_v0244.md", "check_v0244.py", "compare_v0244.py", "test_v0244_partial_split.py"}
ADDED_DIRS = ("review_0244/", "evidence/v0244_checks/")
ORACLE = ROOT / "evidence/v020_attribution_oracle"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(path, kernel=False):
    names=set()
    for line in path.read_text(encoding="utf-8").splitlines():
        h,n=line.split(None,1)
        if kernel and n=="README.md":
            n="README_STAGE_E.md"
        p=(ROOT if kernel else path.parent)/n
        require(p.resolve().is_relative_to(ROOT) and p not in names and p.is_file(), f"Invalid file {n}")
        require(sha256(p.read_bytes()).hexdigest()==h, f"Digest mismatch for {n}")
        names.add(p)
    print(path.relative_to(ROOT),len(names),"OK")
    return names


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline",nargs="?",type=Path)
    base=parser.parse_args().baseline
    master=ROOT/"SHA256SUMS.txt"
    files=verify(master)
    require(files|{master}=={p for p in ROOT.rglob("*") if p.is_file()},"manifest inventory differs")
    require(not any(p.suffix in {".pyc",".pyo"} or p.name=="__pycache__" for p in ROOT.rglob("*")),
            "unexpected bytecode")
    for p in sorted((ROOT/"evidence").rglob("SHA256SUMS*.txt")):
        verify(p)
    require(len(verify(ROOT/"review_0241/SHA256SUMS.txt"))==6, "review fixture manifest")
    verify(ROOT/"review_0244/SHA256SUMS.txt")
    require((ROOT/"eff_ceiling_props.py").read_bytes()==(ROOT/"review_0241/eff_ceiling_props.py").read_bytes(),
            "reviewer checker changed")
    kernel=verify(ROOT/"evidence/stage_e_v0_3_SHA256SUMS.txt",True)
    require(len(kernel)==36,"kernel count changed")
    amendment6=ROOT/"Stage_F_Gate_v1_3_Amendment_6.md"
    text6 = amendment6.read_text() if amendment6 in files else ""
    require(text6.startswith("# Stage F Gate v1.3, Amendment 6 (adopted 20 December 2026)")
            and "If any order on a loss is referred for disagreement" in " ".join(text6.split()),
            "adopted Amendment 6 missing")
    require(ROOT/"test_v0244_partial_split.py" in files, "missing Case P regression tests")
    require((ROOT/"test_v0243_remainder.py").read_bytes()==
            (ROOT/"review_0243/test_v0243_remainder.py").read_bytes(), "handoff tests changed")
    if base:
        require(base.stat().st_size==BASELINE_SIZE and sha256(base.read_bytes()).hexdigest()==BASELINE,
                "incorrect v0.24.3 baseline")
        with ZipFile(base) as zf:
            old_files = {n[len(PREFIX):]: n for n in zf.namelist() if n.startswith(PREFIX) and not n.endswith("/")}
            current = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file()}
            require(set(old_files) <= current, f"removed since v0.24.3: {sorted(set(old_files)-current)}")
            added = current - set(old_files)
            require(ADDED <= added and all(n in ADDED or n.startswith(ADDED_DIRS) for n in added),
                    f"unexpected additions: {sorted(n for n in added if n not in ADDED and not n.startswith(ADDED_DIRS))}")
            def old(name):
                return zf.read(old_files[name])
            differ = {n for n in old_files if old(n) != (ROOT/n).read_bytes()}
            require(differ == CHANGED, f"changed files differ from specification: {sorted(differ ^ CHANGED)}")
            def single(name, a, b):
                data = old(name)
                require(data.count(a) == 1 and (ROOT/name).read_bytes() == data.replace(a, b),
                        f"{name} changed beyond {b.decode()!r}")
            single("stage_f/orders.py", BEFORE.encode(), AFTER.encode())
            single("plant_bugs.py", (BEFORE + "\\n").encode(), (AFTER + "\\n").encode())
            single("stage_f/ledger.py", b'"stage_f_v0.24.3"', b'"stage_f_v0.24.4"')
            single("tests/stage_f_v021_checks.py", b'"stage_f_v0.24.3"', b'"stage_f_v0.24.4"')
            token=b"            single_over = {"
            end=b"            final_over = self._over_budget"
            def individual(data):
                return data[data.index(token):data.index(end)]
            require(individual(old("stage_f/orders.py"))==individual((ROOT/"stage_f/orders.py").read_bytes()),
                    "joint per-order gate changed")
        print(f"v0.24.3 baseline: {len(old_files)-len(differ)} files byte-identical, {len(differ)} changed as "
              f"specified (engine: one line), {len(added)} added")
    cmd=[sys.executable,"-I",str(ORACLE/"stage_f_v020_crosscheck_strict.py"),str(ORACLE)]
    for name,extra,expected in [
            ("v0.20 stored fixtures",["--grid",str(ORACLE/"v020.csv"),"--nested",str(ORACLE/"v020.txt")],0),
            ("historical v0.19 grid + v0.18 nested",[],1)]:
        r=subprocess.run(cmd+extra,capture_output=True,text=True)
        expect=("Grid 0/72 failed","Nested 0/8 failed") if not expected else ("Grid 30/72 failed","Nested 3/8 failed")
        require(r.returncode==expected and all(s in r.stdout for s in expect),r.stdout+r.stderr)
        print(name, "exit", r.returncode, *expect)
    # Generate independent fresh outputs in a temporary directory so the
    # release check never rewrites its own reference files or manifest.
    with tempfile.TemporaryDirectory() as temp:
        grid, nested = Path(temp)/"grid.csv", Path(temp)/"nested.txt"
        for script, args in [("probe_option_a.py", [str(grid)]), ("check.py", ["--live"])]:
            proc = subprocess.run([sys.executable, "-B", str(ORACLE/script), *args], cwd=ROOT,
                                  env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True)
            require(proc.returncode == 0, (proc.stdout + proc.stderr).decode(errors="replace"))
            if script == "check.py":
                nested.write_bytes(proc.stdout)
        require(grid.read_bytes() == (ORACLE/"v020.csv").read_bytes() == (ORACLE/"expected.csv").read_bytes(),
                "live grid differs from release or independent predictions")
        require(nested.read_text().splitlines() == (ORACLE/"v020.txt").read_text().splitlines(),
                "live nested results differ from release")
        live = subprocess.run(cmd+["--grid",str(grid),"--nested",str(nested)], capture_output=True, text=True)
        require(live.returncode == 0 and "Grid 0/72 failed" in live.stdout and "Nested 0/8 failed" in live.stdout,
                live.stdout+live.stderr)
        print("Live v0.24.4 grid and nested runs match the v0.20 fixtures byte for byte and pass strict checks")
    subprocess.run([sys.executable,"-B",str(ROOT/"check_v0244.py")],cwd=ROOT,check=True)
    print("Release checks passed")


if __name__=="__main__":
    main()
