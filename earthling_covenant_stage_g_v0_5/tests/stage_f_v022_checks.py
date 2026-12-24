"""Stage F v0.22 controls supplementing the unedited v0.21 external review."""
from dataclasses import replace
from fractions import Fraction as F
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from stage_f.coupling import preservation_fill
from stage_f.holon import CaseKind
from stage_f.orders import Orders, Standing
from tests.stage_f_v021_fixtures import Scene, PANELS, ROSTER, OUTSIDE


def nested(child, parent, approved=True, low=F(1, 2), high=F(3)):
    """A and B get one each automatically. Only the child may rely on the lower ceiling."""
    a, b = ('leaf','a'), ('other','b')
    auto = {a:F(1),b:F(1)}
    ancestors={'leaf':('leaf','child','parent'), 'child':('child','parent'),
               'other':('other','parent'), 'parent':('parent',)}
    inside={'parent':[a,b],'child':[a]}
    def divide(asks,spent,kept):
        room=F(2)-sum(spent.values())-sum(kept.values())
        return preservation_fill(asks,(),[(list(asks),room)])
    def auth(order,k):
        return F(5) if approved or order.order_id=='p' else F(0)
    solver=Orders(ancestors,inside,auto,(),auto,divide,{},{'c':low,'p':high},auth)
    def make(order_id,amounts):
        return Standing(SimpleNamespace(order_id=order_id,exception=True,loss_id='L'),amounts,amounts)
    orders={'parent':make('p',{a:F(parent[0]),b:F(parent[1])}),
            'child':make('c',{a:F(child)})}
    result=solver.settle(orders,{})
    return solver,result


class Admission(TestCase):
    def test_idle_exception_does_not_authorize_joint_displacement(self):
        # The child shifts a verified unit from B to D. The parent alone
        # still serves both. Together the tighter asks would serve A at
        # B's expense, although the child authorised no displacement.
        a,b,d=('A','a'),('B','b'),('D','d')
        paths={'A':('A','root'),'B':('B','mid','root'),'D':('D','mid','root'),
               'mid':('mid','root'),'root':('root',)}
        inside={'mid':[b,d],'root':[a,b,d]}
        auto={a:F(0),b:F(1),d:F(1)}
        need={a:F(1),b:F(1),d:F(2)}
        def divide(asks,spent,kept):
            room=F(2)-sum(spent.values())-sum(kept.values())
            return preservation_fill(asks,(),[(list(asks),room)],{a:F(2)})
        solver=Orders(paths,inside,need,{a},auto,divide,{},{'shift':F(3)},lambda *_:F(3))
        def request(oid,exc,asks):
            order=SimpleNamespace(order_id=oid,exception=exc,loss_id='L' if exc else None)
            return Standing(order,asks,divide(asks,{},{}))
        orders={'mid':request('shift',True,{b:F(0),d:F(2)}),
                'root':request('ceiling',None,{a:F(1),b:F(1),d:F(1)})}
        result=solver.settle(orders,{})
        self.assertEqual(set(solver.admissible),{'mid','root'})
        self.assertEqual(result.paid,auto)
        self.assertEqual(set(result.aside),{'mid','root'})
        for reason in result.aside.values():
            self.assertIn('displace demonstrated continuity',reason)
        self.assertEqual(solver.replay({'mid'}).paid,{a:F(0),b:F(0),d:F(2)})
        self.assertEqual(solver.replay({'root'}).paid,auto)

    def test_rejected_unapproved_lower_limit_does_not_bind_parent(self):
        solver,result=nested(F(1,2),(F(1,4),1),approved=False)
        self.assertEqual(result.applied,{'parent':'p'})
        self.assertEqual(result.uses['parent'].counted,F(3,4))
        self.assertEqual(set(solver.admissible),{'parent'})
        self.assertEqual(solver.replay(['parent']).paid,result.paid)
        self.assertEqual(solver.replay([]).paid,result.auto)

    def test_spent_limit_does_not_move_to_another_claimant(self):
        solver,result=nested(F(1,2),(1,F(1,4)))
        self.assertEqual(result.applied,{'parent':'p'})
        self.assertEqual(set(solver.admissible),{'parent'})
        self.assertEqual(solver.replay(['parent']).uses,result.uses)

    def test_exhausted_ceiling_protects_same_claim_in_both_paths(self):
        solver,result=nested(F(1,2),(F(1,4),1))
        self.assertEqual(result.applied,{})
        self.assertFalse(solver.admissible)
        self.assertEqual(solver.replay([]).paid,result.auto)
        self.assertEqual(result.paid,result.auto)

        # A smaller parent cut fits alone. A separate debit would reach the
        # protected ceiling exactly. The joint replay must still refer both.
        a,b=('leaf','a'),('side','b')
        auto={a:F(1),b:F(1)}
        paths={'leaf':('leaf','child','parent'),'child':('child','parent'),
               'parent':('parent',),'side':('side',)}
        inside={'parent':[a],'child':[a],'side':[b]}
        solver=Orders(paths,inside,auto,(),auto,lambda asks,spent,kept:dict(asks),
                      {},{'p':F(2),'c':F(1,2),'s':F(2)},lambda *_:F(5))
        def request(name,k,amt):
            return Standing(SimpleNamespace(order_id=name,exception=True,loss_id='L'),
                            {k:amt},{k:amt})
        d=solver.settle({'side':request('s',b,F(3,4)),'parent':request('p',a,F(3,4)),
                         'child':request('c',a,F(1,2))},{})
        self.assertEqual(set(solver.admissible),{'parent','side'})
        self.assertEqual(d.applied,{})
        self.assertEqual(solver.replay({'parent'}).paid[a],F(3,4))
        self.assertEqual(solver.replay({'side','parent'}).paid,d.paid)

    def test_joint_constraints_do_not_disqualify_a_solo_order(self):
        solver,result=nested(F(3,4),(F(1,4),1))
        self.assertEqual(set(solver.admissible),{'parent','child'})
        self.assertEqual(result.applied,{'child':'c'})
        self.assertEqual(solver.replay(['parent']).applied,{'parent':'p'})
        self.assertEqual(solver.replay(['child','parent']).paid,result.paid)

    def test_physical_refusal_is_a_solo_failure(self):
        real=Orders._account
        def account(o,left,paid,applied):
            if set(left)=={'child'}:
                return {'child':'residual lacks authority'},{},{},(),{}
            return real(o,left,paid,applied)
        with patch.object(Orders,'_account',account):
            solver,result=nested(F(3,4),(1,F(3,4)))
            self.assertEqual(set(solver.admissible),{'parent'})
            self.assertEqual(result.applied,{'parent':'p'})

    def test_final_debit_is_checked_on_solo_settlement(self):
        real=Orders._account
        def account(o,left,paid,applied):
            refused,uses,cuts,moves,extra=real(o,left,paid,applied)
            if set(left)=={'child'} and 'child' in uses:
                uses['child']=replace(uses['child'],counted=F(1,2))
            return refused,uses,cuts,moves,extra
        with patch.object(Orders,'_account',account):
            solver,result=nested(F(3,4),(1,F(3,4)))
            self.assertEqual(set(solver.admissible),{'parent'})
            self.assertEqual(result.applied,{'parent':'p'})


class Referral(TestCase):
    def test_signal_now_with_original_deadlines(self):
        s=Scene('hold-a','root-holds-c',last=6)
        t=s.tree
        roster={m.member_id for p in (PANELS['hold-a'], PANELS['root-holds-c']) for m in p}
        for node,kind,due in [('A',CaseKind.REALLOCATION_CUT,2),('root',CaseKind.WITHHELD,3)]:
            cid=s.case(node,kind).case_id
            before=t.checkpoint()
            a=t.review_eligibility(cid,roster)
            self.assertTrue(a['exhausted'] and a['escalate_now'])
            self.assertEqual(dict(a['referral']),{'case_id':cid,'reason':'panel_exhausted',
                                                   'as_of_round':2,'due_after_round':due})
            self.assertEqual(before,t.checkpoint())
            self.assertFalse(t.review_eligibility(cid,ROSTER)['escalate_now'])
            t.complete_review(cid,'independent',OUTSIDE,ROSTER)
            self.assertIsNone(t.review_eligibility(cid,roster)['referral'])

    def test_proof_and_overlap_stay_distinct(self):
        s=Scene('hold-a','root-holds-c',hold=F(1,3))
        rec=s.record('A',CaseKind.WITHHELD)
        self.assertEqual((rec['contributing_orders'],rec['overlap_excluded_orders'],
                          rec['precautionary_orders']),(['hold-a'],['root-holds-c'],[]))
        self.assertEqual({name for r,k,name in s.case('A',CaseKind.WITHHELD).acts if k=='order'},
                         {'hold-a','root-holds-c'})
        self.assertTrue({'P1','P2','P9','P10'} <= set(rec['review_exclusions']))

    def test_limit_excludes_without_creating_evidence(self):
        with patch('stage_f.causation.LIMIT',1):
            s=Scene('hold-a','root-holds-c')
        rec=s.record('root',CaseKind.WITHHELD)
        self.assertEqual((rec['contributing_orders'],rec['overlap_excluded_orders'],
                          rec['precautionary_orders']),([],[],['hold-a','root-holds-c']))
        self.assertEqual(rec['determination'][0]['contributing'],rec['precautionary_orders'])
        self.assertFalse(rec['determination'][0]['witnesses'])
        self.assertTrue({'P1','P2','P9','P10'} <= set(rec['review_exclusions']))
