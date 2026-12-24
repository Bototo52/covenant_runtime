"""Real orders through the public settlement APIs. Run with PYTHONPATH=<extracted v0.21>."""
from fractions import Fraction as F
from tests.stage_f_fixtures import (commons, person, family, with_shock, backed, PANEL, APPEAL_VOTES, PanelVote)
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES,CaseKind

def panel(i):
    return (PanelVote(f'judge{i}a',True),PanelVote(f'judge{i}b',True))

def ids(p):
    return {v.member_id for v in p}

def setup(n, bad=False, active=1, last=5, previous=None):
    names=[f'unit{i:02d}' for i in range(n)]
    def opening():
        return family(commons(1000,k=1200,floor=200,target=600,flow=100),
                      {j:(person(j+'x',2,0,0),person(j+'y',2,0,0)) for j in names},
                      {j:commons(21) for j in names})
    twin,inputs=opening()
    prior=twin.run_round(1,inputs)
    t,x=opening()
    for j in names:
        x=with_shock(x,j,F(21)-prior.nodes[j].flow.step.closing_stock)
    if previous:
        from dataclasses import replace
        x["unit00"]=replace(x["unit00"],sponsors={"unit00x":previous})
    first=t.run_round(1,x)
    if previous:
        x["unit00"]=replace(x["unit00"],sponsors={})
    for i,j in enumerate(names):
        c=next(c for c in first.nodes[j].open_cases if c.kind in SHORTAGES)
        values=(F(1,4), F(3,4)) if i<active else (F(1,2), F(1,2))
        exc=None
        if i==n-1 and bad:
            # Keeping 1/4 would reach a strict 1/4 loss ceiling
            values=(F(1,4),F(1,2))
            exc=backed(t,ContinuityException(F(1,4),"loss","doc","lab",True,True,APPEAL_VOTES,PANEL,loss_id="thin"),j)
        p=panel(i)
        t.issue_panel_order('o'+str(i),c.case_id,{(j,j+s):v for s,v in zip('xy',values)},'local',p,ids(p),2,last,exc)
    return t,x

def show(n,bad=False):
    t,x=setup(n,bad)
    r=t.run_round(2,x)
    rec=r.nodes['unit00'].record.payload['causal_review'][0]
    f=rec['determination'][0]
    print(n,bad,'applied',sum(bool(node.panel_order_applied) for node in r.nodes.values()),'last order',r.nodes[f'unit{n-1:02d}'].panel_order_set_aside)
    print(f, 'ledger problems',t.problems(t.checkpoint()), flush=True)

if __name__=='__main__':
    for n,bad in [(3,False),(3,True),(13,False),(13,True),(12,False)]:
        show(n,bad)
