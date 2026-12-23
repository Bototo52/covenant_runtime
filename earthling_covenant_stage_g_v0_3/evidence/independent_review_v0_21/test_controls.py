"""Independent controls for review persistence, the release comparison and distinct losses."""
import unittest
from fractions import Fraction as F
from tests.stage_f_v021_fixtures import Scene, OUTSIDE, CaseKind, got, PANELS, ROSTER
from tests.test_stage_f_interactions import two_levels
from scenes import setup, ids, panel


class Followup(unittest.TestCase):
    def test_two_losses_and_one_physical_hold(self):
        for loss in [('winter','flood'),('flood','winter'),('winter','winter')]:
            for amount in (F(1,12), F(2,9), F(1,4)):
                terms={'A':F(3,4)-amount,'B':F(3,4)}
                t, base, (rep,)=two_levels({'root':terms,'mid':terms},loss=loss)
                self.assertEqual(sum(base)-sum(got(rep,'A','B')),amount)
                self.assertEqual(rep.nodes['root'].kept_back,amount)
                self.assertEqual(sum(t.loss_usage(k) for k in set(loss)),len(set(loss))*amount)
                for n in ('root','mid'):
                    rec=rep.nodes[n].record.payload['causal_review'][0]
                    self.assertEqual(set(rec['determination'][0]['contributing']),{'order-root','order-mid'})
                self.assertFalse(t.problems(t.checkpoint()))

    def test_pause_and_control(self):
        for on_time in (True,False):
            s=Scene('hold-a','mid-moves','root-holds-c',last=5)
            if on_time:
                s.tree.complete_review(s.case('A',CaseKind.REALLOCATION_CUT).case_id,'confirmed',OUTSIDE,ROSTER)
            result=s.tree.run_round(3,s.x)
            self.assertEqual(got(result,*'ABC'),(F(1,2),F(5,6),F(1,2)) if on_time else (F(2,3),)*3)
            self.assertEqual(s.tree.loss_usage('M'),F(1,3) if on_time else F(1,6))
            self.assertFalse(s.tree.problems(s.tree.checkpoint()))

    def test_group_only_referral_does_not_narrow_scope(self):
        # Two individually lawful orders can be set aside together. Retain them
        # for the inquiry on a third independent branch.
        from tests.test_stage_f_interactions import exception
        from tests.stage_f_fixtures import backed
        t,x=setup(3)
        for i in (1,2):
            unit=f'unit0{i}'
            case=t.orders[i].case_id
            t.issue_panel_order('joint'+str(i),case,{(unit,unit+'x'):F(1,4),(unit,unit+'y'):F(1,2)},
                                'shared strict limit',panel(i+3),ids(panel(i+3)),2,2,
                                backed(t,exception(F(1,2),'common'),'root'))
        r=t.run_round(2,x)
        self.assertTrue(all(r.nodes[n].panel_order_set_aside for n in ('unit01','unit02')))
        rec=r.nodes['unit00'].record.payload['causal_review'][0]
        self.assertEqual(set(rec['determination'][0]['examined']),{'o0','joint1','joint2'})
        self.assertEqual(rec['determination'][0]['contributing'],['o0'])

    def test_excess_count_cannot_pause_a_reviewed_sibling(self):
        t,x=setup(13,bad=True,active=2)
        r2=t.run_round(2,x)
        self.assertIn('ceiling',r2.nodes['unit12'].panel_order_set_aside)
        waiting={c.node_id:c.case_id for c,_ in t.review_queue() if c.kind==CaseKind.REALLOCATION_CUT}
        self.assertEqual(set(waiting),{'unit00','unit01'})
        t.complete_review(waiting['unit01'],'independently reviewed',panel(30),ids(panel(30)))
        # Unit00 is overdue. Unit01 has an independent supply path and a completed review.
        r3=t.run_round(3,x)
        self.assertEqual(r3.nodes['unit00'].awards['unit00x'].preservation,F(1,2))
        self.assertEqual(r3.nodes['unit01'].awards['unit01x'].preservation,F(1,4),
                         r3.nodes['unit01'].panel_order_set_aside)

if __name__=='__main__':
    unittest.main(verbosity=2)
