"""A claimant's earlier unreviewed cut and a fresh order at another level."""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.holon import CaseKind, SHORTAGES
from tests.stage_f_fixtures import (Holon, HolonTree, NodeRoundInput, person, recognize, commons,
                                    got, with_shock, review_cuts)


def change(first='root', second='mid', pay_b=F(1,10), reviewed=False, cap=F(3,2), reverse=False):
    leaves=[Holon('A'),Holon('B')]
    mid=Holon('mid',tuple(leaves[::-1] if reverse else leaves),commons(20+cap))
    t=HolonTree(Holon('root',(mid,),commons(21)))
    data={n:NodeRoundInput((person(n.lower(),2,0,0),)) for n in 'AB'}
    recognize(t,data)
    for node,h in [('mid',cap),('root',F(1))]:
        data=with_shock(data,node,1-(19+h)*F(3,16))

    def settle(r):
        report=t.run_round(r,data)
        assert t.run_round(r,data) is report and not t.problems(t.checkpoint())
        for n in ['root','mid']:
            if hasattr(t.state.nodes[n],"shortage_episode"):
                assert t.state.nodes[n].shortage_episode==1
            if r>1:
                assert any(c.case_id==cases[n] for c in report.nodes[n].open_cases)
            assert report.nodes[n].flow.plan.shortfall>0
            assert report.nodes[n].flow.step.extraction==1
        return report

    opening=settle(1)
    assert got(opening,'A','B')==(F(1,2),)*2
    cases={n:next(c.case_id for c in opening.nodes[n].open_cases if c.kind in SHORTAGES)
           for n in ('root','mid')}

    def file(n,r,letters):
        votes=tuple(PanelVote(v,True) for v in letters)
        t.issue_panel_order(n+str(r),cases[n],{('A','a'):1-pay_b,('B','b'):pay_b},
                            'temporary division',votes,set('MNOPQRSTUV'),r,r)
    file(first,2,'MN')
    prior=settle(2)
    assert got(prior,'B')==(pay_b,)
    if reviewed:review_cuts(t)
    if second:file(second,3,'OP')
    current=settle(3)
    late=any(c.kind==CaseKind.REALLOCATION_CUT and c.node_id=='B' and overdue
             for c,overdue in t.review_queue())
    assert late!=reviewed
    return (got(current,'B')[0],late,tuple(current.nodes[n].panel_order_applied for n in ('root','mid')))

if __name__=='__main__':
    for f in ['root','mid']:
        for s in ['root','mid',None]:
            for done in [False,True]:
                print(f,s,'reviewed',done,change(f,s,reviewed=done))
