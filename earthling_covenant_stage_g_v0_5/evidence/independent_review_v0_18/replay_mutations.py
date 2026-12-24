"""Use from a fresh release root with PYTHONPATH=. Replays each source change against its named check."""
from concurrent.futures import ThreadPoolExecutor
import tempfile,subprocess,os,shutil,sys,re
from pathlib import Path
from collections import Counter
from plant_bugs import BUGS
evidence=Path('evidence/stage_f_planted_bugs.txt').read_text().splitlines()[:-1]
assert len(BUGS)==len(evidence)==223
def trial(i):
    label,mod,a,b=BUGS[i]
    row=evidence[i]
    assert row.startswith(label),row
    suite,method=re.search(r'noticed by (\w+): (\w+)',row).groups()
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)/'release'
        shutil.copytree(Path.cwd(),root,ignore=shutil.ignore_patterns('__pycache__'))
        p=root/'stage_f'/mod
        s=p.read_text()
        assert s.count(a)==1 and a!=b
        p.write_text(s.replace(a,b))
        args=['tests/test_stage_f_acceptance.py'] if suite=='acceptance' else ['-m','unittest','-f','-k','*.'+method,'tests.test_stage_f_'+suite]
        z=subprocess.run([sys.executable,'-B',*args],env=dict(os.environ,PYTHONPATH='.'),cwd=root,capture_output=True,text=True)
        output=z.stdout+z.stderr
        kind='MISSING'
        if z.returncode==1:
            if suite=='acceptance' and 'GateFailure: '+method in output:kind='acceptance'
            elif 'FAIL: '+method in output:kind='failure'
            elif 'ERROR: '+method in output:kind='error'
        return (kind, f'{i:03} {label} | {suite}.{method} | {kind}' + ((' '+output[-500:]) if kind=='MISSING' else ''))
counts=Counter()
with ThreadPoolExecutor(3) as pool:
    for kind,line in pool.map(trial,range(len(BUGS))):
        print(line,flush=True)
        counts[kind]+=1
print(counts)
sys.exit(int(bool(counts['MISSING'])))
