"""Small public-API tests of Amendment 2, using unmodified v0.10."""
from fractions import Fraction as F
from stage_b.verification import PanelVote as Vote
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import (
    commons, family, got, person, with_shock, VOTES, APPEAL_VOTES, APPROVAL_VOTES, PANEL,
)
from tests.test_gate_v13_loss_register import exc, place_order

MEMBERS=PANEL | {"P7","P8","attestor","clinic","other","lab","b"}
REG=(Vote("P7",True),Vote("P8",True))
HALF,AMT,CAP=F(1,2),F(2,5),F(6,5)
CUT={"A":HALF,"B":F(1,10)}
PLAIN={"A":F(9,10),"B":F(1,10)}

def base():
    t,x=family(commons(21),{n:(person(n.lower(),2,0,0),) for n in 'AB'})
    first=t.run_round(1,with_shock(x,"root",F(-11,4)))
    assert got(first,'A','B')==(HALF,HALF)
    t.register_loss('winter',CAP,'preservation units','one loss',('d1',),2,'A','lab',True,REG,MEMBERS,last_round=9)
    return t,x,first

def approve(t,votes=APPROVAL_VOTES):
    return t.approve_effect('winter','B',{('B','b'):AMT},'minimum necessary cut','clinic',True,
                            votes,MEMBERS,2,9)

def run(t,x,r=2,keep=False):
    data=with_shock(x,"root",F(-129,40) if keep else F(-11,4))
    rep=t.run_round(r,data)
    assert rep.nodes['root'].flow.step.opening_stock==21
    assert t.run_round(r,data) is rep
    assert t.problems(t.checkpoint())==[]
    return rep

def outcome(t,rep):
    return tuple(str(z) for z in got(rep,"A","B"))+(str(t.loss_usage("winter")),)

def extra_seat(person,role):
    if role=="alternate":
        return Vote('other',False,True,person,False)
    return Vote(person, role=="yes", role=="conflicted")

def overlap(person,role,action="approve"):
    t,x,first=base()
    extra=extra_seat(person,role)
    try:
        if action=="approve":
            approve(t,APPROVAL_VOTES+(extra,))
        else:
            t.attach_loss_evidence("winter","d2","attestor",True,APPEAL_VOTES,MEMBERS)
            t.amend_loss_ceiling("winter",F(3,2),"new estimate",REG+(extra,),MEMBERS,2)
            return 'amended',str(t.losses["winter"].ceiling)
    except (PermissionError,ValueError) as err:
        return 'rejected',type(err).__name__
    place_order(t,first,"root",CUT,exc(CAP,'d1','winter'))
    return outcome(t,run(t,x))

def timing(when,doc="d2"):
    t,x,first=base()
    def attach():
        t.attach_loss_evidence("winter",doc,"P5",True,APPEAL_VOTES,MEMBERS)
    if when=="before":
        attach()
    try:
        approve(t)
    except (PermissionError,ValueError):
        pass
    if when=='after':
        attach()
    place_order(t,first,"root",CUT,exc(CAP,'d1','winter'))
    rep=run(t,x)
    return outcome(t,rep),t.losses['winter'].attested_sources

def duplicate(source):
    t,x,first=base()
    if source:
        t.attach_loss_evidence("winter","d1",source,True,APPEAL_VOTES,MEMBERS)
    run(t,x)
    head=t.checkpoint().head_hash
    try:
        t.approve_effect('winter','B',{('B','b'):AMT},'finding','clinic',True,APPROVAL_VOTES,MEMBERS,3,4)
        verdict="accepted"
    except PermissionError:
        verdict="refused"
    return t.losses['winter'].attested_sources,head,verdict

def repeat(review,renew=False,unused=False):
    t,x,first=base()
    for r in ((2,3) if renew else (2,)):
        place_order(t,first,"root",PLAIN,exc(CAP,"d1","winter") if unused else None,
                    first=r,last=r if renew else 3,name=f"o{r}")
    rows=[]
    for r in (2,3):
        rep=run(t,x,r)
        b=rep.nodes['B']
        # v0.14: an order waits while the review of its last cut is overdue, so a round may have no cut.
        cut=next((c for c in b.open_cases if c.kind==CaseKind.REALLOCATION_CUT),None)
        rows.append((r,str(b.delivered_total),str(b.reallocation_cuts[0][1]) if cut else None,cut and cut.events,
                     b.needs_retrospective_review,[(v.node_id,late) for v,late in t.review_queue()
                                                  if v.kind==CaseKind.REALLOCATION_CUT]))
        if r==2 and review:
            t.complete_review(cut.case_id,'reviewed this cut',(Vote('P9',True),Vote('P10',True)),MEMBERS|{'P9','P10'})
    return rows

if __name__=='__main__':
    for person_id in ('P1','P3','P7','lab','P8'):
        for role in ('yes','no','conflicted','alternate'):
            print('extra approval seat',person_id,role,overlap(person_id,role))
    for role in ('yes','no','conflicted','alternate'):
        print('supplemental source on amendment',role,overlap("attestor",role,"amend"))
    for w in ('none','before','after'):
        print('P5 supplemental attestation',w,'approval',timing(w))
    for s in (None,"P5","P6"):
        print('same document attested by',s,duplicate(s))
    for reviewed,renewed,unused in [(False,False,False),(True,False,False),(True,True,False),(True,False,True)]:
        print('reviewed / different order ID / unused exception', reviewed,renewed,unused,repeat(reviewed,renewed,unused))
