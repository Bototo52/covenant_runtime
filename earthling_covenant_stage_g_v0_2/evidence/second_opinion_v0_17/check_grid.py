"""Run from release root with the independent v0.17 review folder on PYTHONPATH after the root."""
import csv
from pathlib import Path
from fractions import Fraction as F
from collections import Counter
from test_v017 import setting
import probe_slack as P

counts = Counter()
bad = []
with (Path(__file__).parent / 'loop.csv').open(newline='') as src:
    for row in csv.DictReader(src):
        if (row['A alone'], row['B alone']) != ('applied A', 'applied B'):
            continue
        params = tuple(F(row[k]) for k in ('small','large','root','child'))
        with setting(*params):
            auto, a, b = P.run(()), P.run(('A',)), P.run(('B',))
            assert a['applied']['A'] and b['applied']['B'], params
            candidate = (a['delivered'][0], b['delivered'][1], auto['delivered'][2])
            fits = sum(candidate) <= params[2]
            expected = candidate if fits else auto['delivered']
            counts['fit' if fits else 'conflict'] += 1
            for seq in ('AB', 'BA'):
                try:
                    r = P.run(('A', 'B'), seq)
                    assert r['conservation'] and not r['ledger_problems']
                    assert r['extraction']['root'] == sum(expected) <= params[2]
                    assert r['delivered'] == expected, (r['delivered'], expected)
                    for n in 'AB':
                        assert bool(r['applied'][n]) == fits
                        assert bool(r['set_aside'][n]) == (not fits)
                except Exception as exc:
                    bad.append((tuple(map(str,params)),seq,type(exc).__name__,str(exc)))
print('Settings', dict(counts), 'failed runs across two filing orders', len(bad))
for line in bad:
    print(line)
assert counts == {'fit': 23, 'conflict': 25}
raise SystemExit(int(bool(bad)))
