"""Independent amendments 4 checks. Use PYTHONPATH=. python3 -B path/to/test_v018_independent.py."""
from fractions import Fraction as F
from unittest.mock import patch
import unittest
from stage_f.coupling import HolonTree, InvariantError
from tests.stage_f_fixtures import (commons, family, got, person, Holon, NodeRoundInput, recognize)
from probe_branches import run


class SharedLoss(unittest.TestCase):
    def check_group(self, limit, overlap=None):
        for inside,outside in [('AB','C'),('AC','B'),('BC','A')]:
            for seq in ('ABCM','MCBA'):
                with self.subTest(inside=inside,outside=outside,seq=seq):
                    self.assertEqual(run(seq,limit,inside,outside,overlap),
                                     ((F(1),)*3,F(3,5),('mid',),('A','B','C')))

    def test_one_joint_ceiling_before_dropping_inner_orders(self):
        self.check_group(F(1))

    def test_mixed_ceilings_include_ungrouped_peer(self):
        self.check_group(F(13,10),'A')

    def test_control_no_parent(self):
        self.assertEqual(run('ABC'),((F(1),)*3,F(3,5),(),('A','B','C')))

    def test_control_only_joint_total_reaches_limit(self):
        self.check_group(F(6,5))

    def test_control_all_fit(self):
        self.assertEqual(run(limit=F(13,10)),((F(4,5),)*3,F(6,5),('A','B','C','mid'),()))


def fixture(tier):
    people = {'A':(person('a',2,0,0,True),), 'B':(person('b',0,0,1),)}
    if tier=='root':
        return family(commons(21),people)
    mid=Holon('mid',tuple(Holon(n,commons=commons()) for n in 'AB'),commons(21))
    t=HolonTree(Holon('root',(mid,),commons(100)))
    x={n:NodeRoundInput(p) for n,p in people.items()}
    recognize(t,x)
    return t,x


class SourceEligibility(unittest.TestCase):
    def test_clean_order_flow(self):
        for tier in ('root','mid'):
            t,x=fixture(tier)
            r=t.run_round(1,x)
            f=r.nodes[tier].flow
            self.assertEqual((f.plan.ordinary,f.plan.exception,f.plan.reserve_draw),(0,1,0))
            self.assertEqual(got(r,'A','B'),(0,0))
            self.assertEqual(f.step.extraction,0)

    def check_source(self,tier):
        t,x=fixture(tier)
        cp,state=t.checkpoint(),t.state
        real=t._pay_surplus
        injected=[]
        def wrong_source(*args,**kwargs):
            paid,waiting,scarce,sized=real(*args,**kwargs)
            self.assertEqual(paid[('B','b')],0)
            injected.append(True)
            # Alter only the internal surplus award. Supply, standing, evidence and demand stay intact.
            return {**paid,('B','b'):F(1)},waiting,scarce,sized
        with patch.object(t,'_pay_surplus',side_effect=wrong_source):
            with self.assertRaises(InvariantError):
                r=t.run_round(1,x)
                f=r.nodes[tier].flow
                print(tier,'accepted', 'ordinary',f.plan.ordinary,'exception',f.plan.exception,
                      'preservation',f.preservation_paid,'other',f.other_paid,
                      'harvest',f.step.extraction,'conserved',f.step.conservation_holds(),
                      'ledger problems',t.problems(t.checkpoint()),flush=True)
        self.assertEqual(injected,[True])
        self.assertEqual(t.checkpoint(),cp)
        self.assertEqual(t.state,state)
        self.assertFalse(t.problems(cp))
        clean=t.run_round(1,x)
        self.assertEqual(got(clean,'A','B'),(0,0))
        self.assertEqual(t.run_round(1,x),clean)

    def test_exception_cannot_pay_surplus_at_root(self):
        self.check_source('root')

    def test_exception_cannot_pay_surplus_at_mid(self):
        self.check_source('mid')


if __name__=='__main__':
    unittest.main(verbosity=2)
