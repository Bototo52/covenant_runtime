"""Compare reviewer cases and three seeded streams against extracted v0.24.2."""
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent

def sample(path):
    cmd = [sys.executable,'-B',str(root/'compare_r2.py'),'--sample',str(path)]
    return json.loads(subprocess.check_output(cmd))

def cases(path):
    code = "from review_0241.cases import CASES\nfor make in CASES.values(): make()"
    return subprocess.check_output([sys.executable,'-B','-c',code],cwd=path)

if __name__=='__main__':
    baseline = Path(sys.argv[1]).resolve()
    if 'stage_f_v0.24.2"' not in (baseline/'stage_f/ledger.py').read_text():
        raise SystemExit('Supply the extracted v0.24.2 package root')
    if cases(baseline)!=cases(root):
        raise SystemExit('Reviewer output changed')
    print('C1–C10, C4b and C6b identical',flush=True)
    previous,current = sample(baseline),sample(root)
    if len(previous)!=12000 or current!=previous:
        raise SystemExit('Single-ceiling differential mismatch')
    print('12,000 identical direct settlements, seeds 2412, 7 and 99')
