"""Replays the release's acknowledged parent reassignment example, then tests who can close the cut review."""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.holon import CaseKind, SHORTAGES
from stage_f.coupling import ContinuityException
from tests.stage_f_fixtures import (PANEL, VOTES, APPEAL_VOTES, FRESH_VOTES, backed, commons, family,
                                    got, person, with_shock)
import unittest
PARENT=tuple(PanelVote(n,True) for n in ('X1','X2'))
ROSTER=PANEL|{'X1','X2'}


def run(parent,hold,reviewer):
    t,x=family(commons(F(43,2)),{'A':(person('holder',2,0,0),),'B':(person('receiver',2,0,0),)},
               {n:commons(21) for n in 'AB'})
    data=with_shock(x,'root',F(-9,4))
    for n in 'AB':
        data=with_shock(data,n,F(3,4)-(21-F(3,4))*F(3,16))
    first=t.run_round(1,data)
    def case(n):
        return next(c.case_id for c in first.nodes[n].open_cases if c.kind in SHORTAGES)
    if hold:
        exc=ContinuityException(F(5),'prevent greater loss','winter','lab',True,True,APPEAL_VOTES,PANEL,loss_id='L')
        t.issue_panel_order('hold',case('A'),{('A','holder'):F(1,2)},'preservation',VOTES,PANEL,2,2,backed(t,exc,'A'))
    if parent:
        t.issue_panel_order('parent',case('root'),{('A','holder'):F(1,2),('B','receiver'):F(1)},'priority',PARENT,ROSTER,2,2)
    r=t.run_round(2,x)
    assert got(r,'A','B')==(F(1,2), F(1) if parent else F(3,4))
    assert bool(r.nodes['root'].panel_order_applied)==parent and bool(r.nodes['A'].panel_order_applied)==hold
    cuts=[c for c,_ in t.review_queue() if c.kind in (CaseKind.WITHHELD,CaseKind.REALLOCATION_CUT)]
    outcomes=[]
    for c in cuts:
        ids=sorted(name for _,kind,name in c.acts if kind=='order')
        try:
            t.complete_review(c.case_id,'review of affected continuity',reviewer,ROSTER)
            status='accepted'
        except PermissionError:
            status='refused'
        outcomes.append((c.kind.value,c.due_after(2),ids,status))
    pending=[c.case_id for c,_ in t.review_queue() if c.kind in (CaseKind.WITHHELD,CaseKind.REALLOCATION_CUT)]
    return outcomes,pending


class Scope(unittest.TestCase):
    def test_parent_alone_cannot_close(self):
        self.assertTrue(run(True,False,PARENT)[1])
    def test_independent_review_can_close(self):
        self.assertFalse(run(True,True,FRESH_VOTES)[1])
    def test_joint_cut_requires_someone_outside_both_panels(self):
        self.assertTrue(run(True,True,PARENT)[1], 'the parent panel closed every review of a cut it co-directed')

if __name__=='__main__':
    for p,h in ((True,False),(False,True),(True,True)):
        for name,panel in [('parent',PARENT),('child',VOTES),('independent',FRESH_VOTES)]:
            print('parent',p,'child',h,'reviewer',name,run(p,h,panel),flush=True)
    unittest.main(verbosity=2)
