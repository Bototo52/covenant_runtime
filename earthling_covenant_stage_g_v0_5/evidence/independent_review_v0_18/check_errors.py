"""Replay the reported first error from each edited source copy that raised in the bundled evidence."""
from pathlib import Path
from tempfile import TemporaryDirectory
from plant_bugs import BUGS
import re,os,sys,shutil,subprocess
lines=[line for line in Path(sys.argv[1]).read_text().splitlines() if not line.startswith('+ ')]
assert len(lines)==len(BUGS)+1
for i,(name,mod,before,after) in enumerate(BUGS):
    line=lines[i]
    if 'stopped with an error' not in line: continue
    label,suite,method=re.fullmatch(r'(.*?)noticed by (\w+): (\w+) \(stopped with an error\)',line).groups()
    assert label.strip()==name
    with TemporaryDirectory() as d:
        p=Path(d)/'src'
        shutil.copytree(Path.cwd(),p,ignore=shutil.ignore_patterns('__pycache__'))
        f=p/'stage_f'/mod
        s=f.read_text()
        assert s.count(before)==1
        f.write_text(s.replace(before,after))
        r=subprocess.run([sys.executable,'-B','-m','unittest','-k','*.'+method,'tests.test_stage_f_'+suite],
                         cwd=p,env=dict(os.environ,PYTHONPATH='.'),capture_output=True,text=True)
        assert r.returncode==1 and 'ERROR: '+method in r.stderr and 'Ran 1 test in ' in r.stderr,r.stderr
        error=r.stderr.rsplit("-"*70,1)[0].rstrip().splitlines()[-1]
        print(i,name,method,error,sep=' | ',flush=True)
