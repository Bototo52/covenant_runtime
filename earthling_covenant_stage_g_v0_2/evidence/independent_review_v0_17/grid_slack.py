"""Matched grid for probe_slack.py: where each sibling order applies alone, what happens when both are filed?

Varies the small and large all-or-nothing needs in A and B, the root's supply and each child's supply. C keeps one
all-or-nothing need of 1/2 and an ample local commons. Writes one CSV row per setting.

Usage: PYTHONPATH=<release>:<this folder> python3 -B grid_slack.py out.csv
"""
from collections import Counter
from fractions import Fraction as F
from itertools import product
import csv
import sys

import probe_slack as P

SMALLS = (F(1, 5), F(3, 10), F(2, 5))
LARGES = (F(2, 5), F(1, 2), F(3, 5))
ROOTS = (F(3, 5), F(7, 10), F(4, 5), F(9, 10), F(1))
CHILDREN = (F(1, 2), F(3, 5), F(7, 10))


def outcome(active):
    try:
        r = P.run(active)
    except StopIteration:
        return 'no shortage case to order on', None
    except Exception as e:                                   # the round could not be settled at all
        return f'not settled: {type(e).__name__}: {e}', None
    applied = tuple(n for n in 'AB' if r['applied'][n])
    return 'applied ' + ('+'.join(applied) or 'none'), r


def main(path):
    tally = Counter()
    with open(path, 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['small', 'large', 'root', 'child', 'A alone', 'B alone', 'both', 'both root extraction'])
        for small, large, root, child in product(SMALLS, LARGES, ROOTS, CHILDREN):
            if large <= small:
                continue
            P.SMALL, P.LARGE, P.ROOT, P.CHILD = small, large, root, child
            P.TARGET.update({'root': 20 + root, 'A': 20 + child, 'B': 20 + child})
            a, _ = outcome(('A',))
            b, _ = outcome(('B',))
            both, r = outcome(('A', 'B'))
            w.writerow([small, large, root, child, a, b, both, '' if r is None else r['extraction']['root']])
            eligible = a == 'applied A' and b == 'applied B'
            tally[('each applies alone' if eligible else 'other', both)] += 1
    for k, v in sorted(tally.items()):
        print(v, k)


if __name__ == '__main__':
    main(sys.argv[1])
