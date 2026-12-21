"""Independent review of v0.21. Run from the extracted root. No edits to release files."""
from fractions import Fraction as F
from dataclasses import replace
import itertools
import unittest
from scenes import setup, panel, ids, CaseKind, PanelVote
from tests.stage_f_v021_fixtures import Scene, ROSTER, PANELS, OUTSIDE
from stage_f import attribution

CUT = CaseKind.REALLOCATION_CUT
HOLD = CaseKind.WITHHELD

def local(tree, report):
    n=report.nodes['unit00']
    case=next(c.case_id for c in n.open_cases if c.kind==CUT)
    rec=n.record.payload['causal_review'][0]
    return case,rec,rec['determination'][0]


class RealTrees(unittest.TestCase):
    def test_12_real_orders(self):
        t,x=setup(12)
        report=t.run_round(2,x)
        case,rec,f=local(t,report)
        self.assertEqual(sum(bool(n.panel_order_applied) for n in report.nodes.values()),12)
        self.assertEqual((f['configurations'],rec['escalated'],f['contributing']),(4096,False,['o0']))
        self.assertFalse(t.review_eligibility(case,ids(panel(1)))['exhausted'])
        t.complete_review(case,'independent',panel(1),ids(panel(1)))
        self.assertFalse(t.problems(t.checkpoint()))

    def test_13_real_orders(self):
        t,x=setup(13)
        report=t.run_round(2,x)
        case,rec,f=local(t,report)
        self.assertEqual(sum(bool(n.panel_order_applied) for n in report.nodes.values()),13)
        self.assertEqual((f['configurations'],rec['escalated'],f['witnesses']),(1,True,[]))
        self.assertEqual(set(f['contributing']),{f'o{i}' for i in range(13)})
        for i in range(13):
            self.assertTrue(t.review_eligibility(case,ids(panel(i)))['exhausted'])
            with self.assertRaises(PermissionError):
                t.complete_review(case,'own',panel(i),ids(panel(i)))
        self.assertIs(report,t.run_round(2,x))
        t.complete_review(case,'independent',panel(14),ids(panel(14)))
        self.assertFalse(t.problems(t.checkpoint()))

    def test_rejected_order_outside_scope(self):
        t,x=setup(3,bad=True)
        report=t.run_round(2,x)
        self.assertIn('ceiling',report.nodes['unit02'].panel_order_set_aside)
        case,rec,f=local(t,report)
        self.assertEqual(set(f['examined']),{'o0','o1'})

    def test_rejected_order_cannot_trigger_escalation(self):
        t,x=setup(13,bad=True)
        report=t.run_round(2,x)
        self.assertIn('ceiling',report.nodes['unit12'].panel_order_set_aside)
        self.assertEqual(sum(bool(n.panel_order_applied) for n in report.nodes.values()),12)
        case,rec,f=local(t,report)
        self.assertFalse(rec['escalated'])
        self.assertEqual(f['configurations'],4096)

    def test_independent_eligible_after_rejected_thirteenth(self):
        t,x=setup(13,bad=True)
        report=t.run_round(2,x)
        case,rec,f=local(t,report)
        self.assertNotIn('o1', [w['order'] for w in f['witnesses']])
        try:
            t.complete_review(case,'independent sibling',panel(1),ids(panel(1)))
        except PermissionError as err:
            self.fail(f'Unrelated review refused after rejected order: {err}')

    def test_sponsor_snapshot(self):
        t,x=setup(1,previous='judge5a')
        report=t.run_round(2,x)
        case,rec,_=local(t,report)
        status=t.review_eligibility(case,ids(panel(5)))
        done=t.complete_review(case,'independent',panel(5),ids(panel(5)))
        self.assertTrue(set(done.voters) <= set(status['eligible']))
        self.assertFalse(set(done.voters) & set(rec['review_exclusions']))

    def test_new_sponsor_is_excluded(self):
        t,x=setup(1)
        x['unit00']=replace(x['unit00'],sponsors={'unit00x':'judge5a'})
        report=t.run_round(2,x)
        case,rec,_=local(t,report)
        self.assertIn('judge5a',rec['review_exclusions'])
        self.assertTrue(t.review_eligibility(case,ids(panel(5)))['exhausted'])
        with self.assertRaises(PermissionError):
            t.complete_review(case,'involved',panel(5),ids(panel(5)))

    def test_blocked_member_as_dissenter_or_alternate(self):
        t,x=setup(1)
        case,_,_=local(t,t.run_round(2,x))
        clean=panel(7)
        for v in [PanelVote('judge0a',False), PanelVote('fresh',False,True,'judge0a',True)]:
            with self.assertRaises(PermissionError):
                t.complete_review(case,'conflict',clean+(v,),ids(clean)|{'fresh','judge0a'})


class FullComparisons(unittest.TestCase):
    def test_every_contributor_and_noncontributor_by_whole_rounds(self):
        # No calls to Inquiry or solver internals. All subsets are actual separate runs.
        for shape,orders in [('nested',('hold-a','mid-moves','root-holds-c')),
                             ('sibling',('hold-a','mid-moves','root-holds-c','side-moves'))]:
            subsets=[frozenset(x) for size in range(len(orders)+1) for x in itertools.combinations(orders,size)]
            scenes={s:Scene(*(o for o in orders if o in s),shape=shape) for s in subsets}
            def measure(s,k,kind):
                r=scenes[s].report
                cut=max(F(),scenes[frozenset()].report.nodes[k[0]].awards[k[1]].preservation-r.nodes[k[0]].awards[k[1]].preservation)
                amount=sum((v for n in r.nodes.values() for _,donor,_,v in n.record.payload['preservation_transfers'] if tuple(donor)==tuple(k)),F())
                return cut, cut-amount if kind=='withheld' else amount
            count=0
            for all_orders,scene in scenes.items():
                for n in scene.report.nodes.values():
                    for rec in n.record.payload['causal_review']:
                        for finding in rec['determination']:
                            count+=1
                            k=finding['claimant']
                            kind=finding['disposition']
                            expected=set()
                            for o in all_orders:
                                for sub in subsets:
                                    if sub <= all_orders-{o}:
                                        a,b=measure(sub,k,kind),measure(sub|{o},k,kind)
                                        if b[0]>a[0] or b[1]>a[1]:
                                            expected.add(o)
                            self.assertEqual(set(finding['contributing']),expected,(shape,all_orders,k,kind))
                            self.assertEqual(measure(all_orders,k,kind)[1],finding['amount'])
            self.assertGreater(count,4)

    def test_contributors_separate_from_overlap(self):
        s=Scene('low-a','mid-moves')
        rec=s.record('A',CUT)
        self.assertEqual(set(rec['review_exclusions']) & ids(PANELS['low-a']),ids(PANELS['low-a']))
        self.assertEqual(rec['determination'][0]['contributing'],['mid-moves'])
        self.assertEqual(rec['contributing_orders'],['mid-moves'])

    def test_mitigating_panel_and_real_hold(self):
        for mids in [(),('mid-moves',)]:
            s=Scene('hold-a',*mids,'root-holds-c')
            self.assertEqual((s.tree.loss_usage('L'),s.tree.loss_usage('M')),(0,F(1,6)))
            cid=s.case('root',HOLD).case_id
            for order in ['hold-a','root-holds-c']:
                with self.assertRaises(PermissionError):
                    s.tree.complete_review(cid,'own',PANELS[order],ROSTER)
            s.tree.complete_review(cid,'unrelated',PANELS['mid-moves'],ROSTER)

    def test_exhaustion_exception_only(self):
        s=Scene('hold-a',last=5,rounds=2)
        cid=s.case('A',HOLD).case_id
        self.assertTrue(s.tree.review_eligibility(cid,ids(PANELS['hold-a']))['exhausted'])
        s.run(3)
        self.assertEqual(s.awards()[0],F(1,2))
        s.run(4)
        self.assertEqual(s.awards(),(F(2,3),)*3)
        self.assertEqual(s.tree.loss_usage('L'),F(1,3))
        s.tree.complete_review(cid,'independent',OUTSIDE,ROSTER)

    def test_equal_tier_two_donors_two_recipients(self):
        a,b,c,d=[(n,n) for n in 'abcd']
        anc={n:(n,'top') for n in 'abcd'}|{'top':('top',)}
        amounts={a:F(2),b:F(4),c:F(-1),d:F(-2)}
        for seq in itertools.permutations(amounts):
            auto={k:F(5) for k in seq}
            paid={k:auto[k]-amounts[k] for k in auto}
            moves,held,more=attribution.match(anc,auto,paid,{'top':'id'},auto)
            self.assertEqual(held,{a:F(1),b:F(2)})
            self.assertFalse(more)
            self.assertEqual({(m.donor,m.recipient):m.amount for m in moves},
                             {(a,c):F(1,3),(a,d):F(2,3),(b,c):F(2,3),(b,d):F(4,3)})

if __name__=='__main__':
    unittest.main(verbosity=2)
