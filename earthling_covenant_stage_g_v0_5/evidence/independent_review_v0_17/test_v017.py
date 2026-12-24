"""Independent checks for Stage F v0.17. Run from the release root with this folder on PYTHONPATH.

    PYTHONPATH=.:$R python3 -B $R/test_v017.py SharedSlack          # published rules; 4 of 6 fail on v0.17
    PYTHONPATH=.:$R python3 -B $R/test_v017.py NestedCeilingScope   # a reading to confirm; 1 of 3 fails on v0.17

No fault switch is set. The examples use unmodified production code and the shared test fixtures.
"""
from fractions import Fraction as F
from itertools import product
import unittest

import grid_slack as G
import probe_nested_ceiling as N
import probe_slack as P


from contextlib import contextmanager


@contextmanager
def setting(small, large, root, child):
    """Temporarily run probe_slack with other needs and supplies."""
    keep = (P.SMALL, P.LARGE, P.ROOT, P.CHILD, dict(P.TARGET))
    P.SMALL, P.LARGE, P.ROOT, P.CHILD = small, large, root, child
    P.TARGET.update({'root': 20 + root, 'A': 20 + child, 'B': 20 + child})
    try:
        yield
    finally:
        P.SMALL, P.LARGE, P.ROOT, P.CHILD, target = keep
        P.TARGET.clear()
        P.TARGET.update(target)


def grid_settings():
    return [s for s in product(G.SMALLS, G.LARGES, G.ROOTS, G.CHILDREN) if s[1] > s[0]]


class SharedSlack(unittest.TestCase):
    """SF07 isolation and Gate v1.2 Rule C: two lawful sibling orders, neither panel outranking the other."""

    def test_each_order_alone_applies(self):
        for n in 'AB':
            r = P.run((n,))
            self.assertEqual(r['applied'][n], f'ord{n}')
            self.assertLessEqual(r['extraction']['root'], P.ROOT)

    def test_no_orders_control(self):
        r = P.run(())
        self.assertEqual(r['delivered'], (F(3, 10), F(3, 10), 0))

    def test_round_settles_with_both_orders(self):
        P.run(('A', 'B'))

    def test_root_supply_never_exceeded(self):
        r = P.run(('A', 'B'))
        self.assertLessEqual(r['extraction']['root'], P.ROOT)
        self.assertFalse(any(r['floor_breach'].values()))

    def test_mirror_image_siblings_treated_alike(self):
        for seq in ('AB', 'BA'):
            r = P.run(('A', 'B'), seq)
            self.assertEqual(bool(r['applied']['A']), bool(r['applied']['B']), r['applied'])

    def test_every_grid_setting_settles_and_treats_siblings_alike(self):
        failures, eligible = [], 0
        for values in grid_settings():
            with setting(*values):
                if G.outcome(('A',))[0] != 'applied A' or G.outcome(('B',))[0] != 'applied B':
                    continue
                eligible += 1
                try:
                    r = P.run(('A', 'B'))
                except Exception as e:                   # the round could not be settled at all
                    failures.append((*values, type(e).__name__))
                    continue
                if bool(r['applied']['A']) != bool(r['applied']['B']):
                    failures.append((*values, 'asymmetric'))
        self.assertEqual(eligible, 48)
        self.assertEqual(failures, [], f'{len(failures)} of {eligible} settings')


class NestedCeilingScope(unittest.TestCase):
    """Gate v1.3 Decision 3 names sibling orders. Proposed reading: nested orders on one loss keep their own limits."""

    def test_nested_orders_apply_without_a_ceiling_change(self):
        rows = N.run(None)
        self.assertEqual([r[2] for r in rows], ['2/5', '4/5'])

    def test_nested_orders_apply_after_an_independent_raise(self):
        rows = N.run('independent panel')
        self.assertEqual(rows[1][3], {'mid': 'order-mid', 'root': 'order-root'})

    def test_nested_orders_with_room_keep_applying_after_an_overlapping_raise(self):
        rows = N.run('overlaps mid panel')
        self.assertEqual(rows[1][3], {'mid': 'order-mid', 'root': 'order-root'})
        self.assertEqual(rows[1][2], '4/5')


if __name__ == '__main__':
    unittest.main(verbosity=2)
