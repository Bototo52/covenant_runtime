"""Recreate the isolated experiment only. Inputs are the two original ZIP files."""
import ast
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

here = Path(__file__).resolve().parent


def unpack(file, digest, folder):
    if hashlib.sha256(Path(file).read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256 for {file}")
    with zipfile.ZipFile(file) as z:
        z.extractall(folder)
    root, = [p for p in folder.iterdir() if p.is_dir()]
    return root


with tempfile.TemporaryDirectory() as tmp:
    space = Path(tmp)
    base = unpack(sys.argv[1], 'ebc0afcd733cde16d00e305637c09678aa487c3ffa86578191fa1bc1fe930237', space/'base')
    kit = unpack(sys.argv[2], '7718b9c45b9494a2cf5756a99060797f4e77ee47471678550e5e379e28801031', space/'kit')
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (base, kit))))

    def run(script, *args):
        return subprocess.check_output([sys.executable, '-B', script, *args], cwd=base, env=env)

    def check(name, actual, reference):
        if actual != reference:
            raise ValueError(name)
        print(name, 'matched')

    csvfile = space/'grid.csv'
    run(kit/'grid_slack.py', csvfile)
    check('Control', csvfile.read_bytes(), (kit/'slack_grid_sequential.csv').read_bytes())
    blocks = {s.targets[0].id: ast.literal_eval(s.value)
              for s in ast.parse((kit/'make_sequential_copy.py').read_text()).body
              if isinstance(s, ast.Assign) and isinstance(s.targets[0], ast.Name)
              and s.targets[0].id in ('SEQUENTIAL', 'V017')}
    p = base/'stage_f'/'orders.py'
    original = p.read_text()
    if original.count(blocks['SEQUENTIAL']) != 1:
        raise ValueError('Missing or ambiguous control loop')
    p.write_text(original.replace(blocks['SEQUENTIAL'], blocks['V017']))
    run(kit/'grid_slack.py', csvfile)
    check('Loop grid', csvfile.read_bytes(), (kit/'slack_grid.csv').read_bytes())
    check('Low stock trace', run(kit/'probe_slack.py'), (kit/'slack.txt').read_bytes())
    check('High stock trace', run(here/'test_shared_supply.py', '--trace'), (here/'high_stock_trace.txt').read_bytes())
    print('The matches reproduce the reported behavior, including failures. This is a v0.16 reconstruction.')
