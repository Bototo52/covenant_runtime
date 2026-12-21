"""Independent constructions for the withdrawn sign-off's breach and selective referral requirements."""
from fractions import Fraction as F
import unittest
from test_v0241_ruling import settle


def paired(limit, prior=F(0), reverse=False, twin=True):
    anc, auto, proposals, caps = {'root': ('root',)}, {}, {}, {}
    for prefix in ('P','Q'):
        parent, child = prefix+'1', prefix+'2'
        anc[parent] = (parent,'root')
        anc[child] = (child,parent,'root')
        a,b = (child,'a'),(child,'b')
        auto[a] = auto[b] = F(1)
        proposals[child] = {a:F(1,2), b:F(1)}
        caps[child] = F(2)
        if twin or prefix == 'P':
            proposals[parent] = {a:F(1,2), b:F(3,2)}
            caps[parent] = limit if prefix == 'P' else F(2)
    if reverse:
        proposals = dict(reversed(list(proposals.items())))
    return settle(anc,auto,proposals,caps,used=prior)


class EffectiveLimits(unittest.TestCase):
    def check_spared(self, cap, prior=F(0), reverse=False, twin=True):
        solver, result = paired(cap,prior,reverse,twin)
        spared = {'P1','Q1'} if twin else {'P1'}
        self.assertEqual(set(result.applied),spared)
        self.assertEqual(set(result.aside),{'P2','Q2'})
        self.assertTrue(all('combined debits' in s for s in result.aside.values()))
        self.assertEqual(result.paid,solver.replay(spared).paid)
        self.assertFalse(result.uses)
        for n in spared:
            self.assertEqual(result.paid[(n[0]+'2','b')],F(3,2))

    def test_lower_limit_single_transfer(self):
        self.check_spared(F(3,4),twin=False)

    def test_lower_limit_twin_transfer(self):
        self.check_spared(F(3,4))

    def test_equality(self):
        self.check_spared(F(1))

    def test_prior_usage(self):
        self.check_spared(F(5,4),F(1,4))

    def test_reverse(self):
        self.check_spared(F(3,4),reverse=True)

    def test_slack(self):
        s,r = paired(F(5,4))
        self.assertEqual(set(r.applied),{'P1','Q1','P2','Q2'})
        self.assertEqual(sum(u.counted for u in r.uses.values()),F(1))
        self.assertEqual(r.uses['P1'].counted,0)
        self.assertEqual(r.uses['P1'].cost,F(1,2))
        self.assertTrue(all(u.cost < s.ceilings[u.order_id] for u in r.uses.values()))
