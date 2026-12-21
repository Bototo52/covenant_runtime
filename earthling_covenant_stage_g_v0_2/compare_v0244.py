"""Compare v0.24.4 with an extracted v0.24.3 tree. Usage: python3 -B compare_v0244.py <v0.24.3 root>

1. Reviewer cases C1-C10, C4b and C6b print identical output.
2. The 12,000 single-ceiling direct settlements of compare_r2.py are identical (one ceiling, so no disagreement).
3. 36,000 mixed-ceiling trees (solver_properties.build, seeds 2412, 7 and 99, ceilings 1/4 to 2): every tree
   settles identically except where v0.24.3 referred a survivor in the same pass as a disagreement. In each such
   tree v0.24.4 must apply a strict superset, every extra order must have been referred by v0.24.3 for combined
   debits, and v0.24.3 must have referred some order on the same loss for disagreement.
"""
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
SEEDS = (2412, 7, 99)
TREES = 12000
KNOWN = [[2412, 3995]]      # Case P; pinned in test_v0244_partial_split.py

MIXED = """
import json, random, sys
from fractions import Fraction as F
from solver_properties import build
from check_variable_limits import solve
out = []
for seed in %r:
    rng = random.Random(seed)
    for i in range(%d):
        c = build(rng)
        caps = {n: F(rng.randint(1, 8), 4) for n in c.proposals}
        s, r = solve(c, caps)
        out.append([seed, i, sorted(r.applied), dict(r.aside),
                    sorted((f"{k[0]}:{k[1]}", str(v)) for k, v in r.paid.items()),
                    {n: c.proposals[n][1] for n in c.proposals}])
json.dump(out, sys.stdout)
""" % (SEEDS, TREES)


def run(path, *args, **kw):
    return subprocess.check_output([sys.executable, '-B', *args], cwd=path, env={'PYTHONPATH': '.'}, **kw)


def cases(path):
    return run(path, '-c', "from review_0241.cases import CASES\nfor make in CASES.values(): make()")


def sample(path):
    return json.loads(run(root, str(root / 'compare_r2.py'), '--sample', str(path)))


def main():
    baseline = Path(sys.argv[1]).resolve()
    if 'stage_f_v0.24.3"' not in (baseline / 'stage_f/ledger.py').read_text():
        raise SystemExit('Supply the extracted v0.24.3 package root')
    if cases(baseline) != cases(root):
        raise SystemExit('Reviewer output changed')
    print('C1–C10, C4b and C6b identical', flush=True)
    previous, current = sample(baseline), sample(root)
    if len(previous) != 12000 or current != previous:
        raise SystemExit('Single-ceiling differential mismatch')
    print('12,000 identical single-ceiling settlements, seeds 2412, 7 and 99', flush=True)
    old, new = json.loads(run(baseline, '-c', MIXED)), json.loads(run(root, '-c', MIXED))
    if len(old) != len(new) or len(old) != TREES * len(SEEDS):
        raise SystemExit('Mixed-ceiling sample size changed')
    differ = []
    for a, b in zip(old, new):
        if a == b:
            continue
        seed, i, applied_a, aside_a, _, loss = a
        applied_b = b[2]
        extra = set(applied_b) - set(applied_a)
        ok = (set(applied_a) < set(applied_b)
              and all('combined debits' in aside_a[n] for n in extra)
              and all(any(loss[m] == loss[n] and 'disagree on its effective ceiling' in aside_a[m] for m in aside_a)
                      for n in extra))
        if not ok:
            raise SystemExit(f'Unexpected difference at seed {seed} index {i}: {a} -> {b}')
        differ.append([seed, i])
        print(f'seed {seed} index {i}: v0.24.4 also applies {sorted(extra)}; '
              f'v0.24.3 referred them for combined debits beside a disagreement on the same loss')
    if differ != KNOWN:
        raise SystemExit(f'Differing trees {differ}, expected {KNOWN}')
    print(f'{len(old):,} mixed-ceiling settlements: {len(old) - len(differ):,} identical, '
          f'{len(differ)} differs only by applying a survivor of a partial split (Case P)')


if __name__ == '__main__':
    main()
