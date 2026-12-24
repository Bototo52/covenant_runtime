"""One withholding under matching nested orders. Can their two panels clear both reviews?"""
from fractions import Fraction as F
from stage_f.holon import CaseKind, SHORTAGES
from stage_f.coupling import ContinuityException
from tests.stage_f_fixtures import (PANEL, VOTES, APPEAL_VOTES, FRESH_VOTES, backed, commons, got, person,
                                  with_shock, Holon, HolonTree, NodeRoundInput, recognize,
                                  REGISTRAR_VOTES, REVIEW_VOTES, REVIEW_PANEL)

def run(mode):
    mid=Holon('mid',(Holon('A'),Holon('B')),commons(21))
    t=HolonTree(Holon('root',(mid,Holon('C')),commons(21)))
    x={n:NodeRoundInput((person(n.lower(),2,0,0,n=='C'),)) for n in 'ABC'}
    recognize(t,x)
    def shocks(q):
        return with_shock(with_shock(x,'root',q),'mid',q)
    first=t.run_round(1,shocks(F(-11,4)))
    t.register_loss('winter', F(3),'units','greater loss',('winter',),2,'root','lab',True,REGISTRAR_VOTES,PANEL)
    panels={'mid':VOTES,'root':FRESH_VOTES}
    for n, panel in panels.items():
        cid=next(c.case_id for c in first.nodes[n].open_cases if c.kind in SHORTAGES)
        ex=ContinuityException(F(3),'protect continuity','winter','lab',True,True,APPEAL_VOTES,PANEL,loss_id='winter')
        t.issue_panel_order('order-'+n,cid,{('A','a'):F(3,5)},'continuity',panel,PANEL,2,4,backed(t,ex,n))
    rows=[]
    for rnd in (2,3,4):
        data=shocks(F(-129,40))
        r=t.run_round(rnd,data)
        assert r==t.run_round(rnd,data) and not t.problems(t.checkpoint())
        cases=[c for c,_ in t.review_queue() if c.kind==CaseKind.WITHHELD]
        results=[]
        if mode!='none' and rnd==2:
            for c in cases:
                votes={'same':panels[c.node_id], 'cross':panels['mid' if c.node_id=='root' else 'root'],
                       'independent':REVIEW_VOTES}[mode]
                try:
                    t.complete_review(c.case_id,'reviewed',votes,PANEL|REVIEW_PANEL)
                    results.append((c.node_id,'accepted'))
                except PermissionError:
                    results.append((c.node_id,'refused'))
        rows.append((rnd,got(r,'A','B'),t.loss_usage('winter'),results))
    return rows
if __name__=='__main__':
    for mode in ('none','same','cross','independent'):
        print(mode,run(mode))
