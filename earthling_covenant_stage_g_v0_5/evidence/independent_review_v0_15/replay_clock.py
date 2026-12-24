"""Run identical public-API clock tests on the clean release and temporary mutants."""
from pathlib import Path
from tempfile import TemporaryDirectory
from plant_bugs import BUGS
import re,os,sys,shutil,subprocess
for i in [None,188,189,190]:
    with TemporaryDirectory() as d:
        p=Path(d)/'src'
        shutil.copytree(Path.cwd(),p,ignore=shutil.ignore_patterns('__pycache__'))
        if i is not None:
            name,mod,before,after=BUGS[i]
            f=p/'stage_f'/mod
            s=f.read_text()
            assert s.count(before)==1
            f.write_text(s.replace(before,after))
        script=Path(__file__).resolve().with_name('test_clock_edges.py')
        r=subprocess.run([sys.executable,'-B',str(script)],cwd=p,
                         env=dict(os.environ,PYTHONPATH='.'),capture_output=True,text=True)
        print('clean' if i is None else str(i)+' '+name)
        print(r.stderr)
        assert 'Ran 3 tests' in r.stderr and 'ERROR:' not in r.stderr
        assert r.returncode==int(i is not None) and (i is None or 'AssertionError' in r.stderr)
