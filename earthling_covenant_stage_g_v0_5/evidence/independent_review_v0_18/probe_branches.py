"""Fresh public-API probes, run with PYTHONPATH=. from Stage F release root."""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES, CaseKind
from tests.stage_f_fixtures import (PANEL, REGISTRAR_VOTES, APPEAL_VOTES, Holon, HolonTree, NodeRoundInput,
                                     commons, got, person, recognize, with_shock, review_cuts)

def run(seq='ABCM',limit=F(1),inside='AB',outer='C',amend=None):
    mid=Holon('mid',tuple(Holon(n,commons=commons(21)) for n in inside)+(Holon('D'),),commons(22))
    t=HolonTree(Holon('root',(mid,Holon(outer,commons=commons(21))),commons(100)))
    x={n:NodeRoundInput((person(n,3,0,0,n=='D'),)) for n in 'ABCD'}
    recognize(t,x)
    def play(rnd,take):
        data=x
        for n in 'ABC':
            data=with_shock(data,n,take-(21-take)*F(3,16))
        data=with_shock(data,'mid',2*take-(22-2*take)*F(3,16))
        r=t.run_round(rnd,data)
        cp=t.checkpoint()
        assert t.run_round(rnd,data)==r and t.checkpoint()==cp and not t.problems(cp)
        return r
    first=play(1,F(1))
    assert got(first,*'ABCD')==(1,1,1,0)
    t.register_loss('L',limit,'units','greater loss',('doc',),2,'root','lab',True,REGISTRAR_VOTES,PANEL)
    def pair(n):return tuple(PanelVote(n+str(i),True) for i in (1,2))
    roster=PANEL|{v.member_id for n in 'ABCM' for v in pair(n)}
    if amend:
        t.amend_loss_ceiling('L',F(2),'new estimate',pair(amend),roster,3)
    for n in seq:
        site='mid' if n=='M' else n
        case=next(c for c in first.nodes[site].open_cases if c.kind in SHORTAGES)
        terms={(k,k):F(4,5) for k in (inside if n=='M' else n)}
        exc=None if n=='M' else ContinuityException(limit,'avoid greater loss','doc','lab',True,True,
                                                   APPEAL_VOTES,PANEL,loss_id='L')
        t.issue_panel_order('order'+n,case.case_id,terms,'preservation',pair(n),roster,2,3,exc)
    second=play(2,F(4,5))
    assert got(second,*'ABC')==(F(4,5),)*3 and t.loss_usage('L')==F(3,5)
    review_cuts(t)
    third=play(3,F(4,5))
    return (got(third,*'ABC'),t.loss_usage('L'),
            tuple(n for n in ['A','B','C','mid'] if third.nodes[n].panel_order_applied),
            tuple(sorted(c.node_id for c,_ in t.review_queue() if c.kind==CaseKind.ORDER_SET_ASIDE)))

if __name__=='__main__':
    for limit in (F(1),F(11,10),F(13,10)):
        for seq in ('ABC','ABCM','MCBA'):
            print(limit,seq,run(seq,limit))
    for n in 'ABC':
        print('mixed',n,run(limit=F(13,10),amend=n))
