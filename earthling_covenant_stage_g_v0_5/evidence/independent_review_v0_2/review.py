"""Behavioral review. Run python3 -B review.py /path/to/earthling_covenant_stage_f_v0_2
FAIL denotes a candidate regression, not a reproduction failure.
"""
import sys
from pathlib import Path
from dataclasses import replace
from fractions import Fraction as F
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from stage_f.coupling import HolonTree
from stage_f.holon import Holon,NodeRoundInput
from stage_f.recognition import SharedAuthority,SharedClaim,default_claims
from stage_f.supply import plan_supply
from stage_b.models import NeedClass, AssignmentClaim, EntityRoundInput
from stage_b.verification import PanelVote
from tests.stage_f_fixtures import commons, person, family, recognize, got, with_shock, evidence, VOTES, PANEL, REVIEWERS, REVIEW_VOTES
P,O=NeedClass.PRESERVATION,NeedClass.OPERATING
checks={}
def case(fn):
    checks[fn.__name__]=fn
    return fn
pair={'A':(person('a',2,0,0),),'B':(person('b',2,0,0),)}
def order(t,case,alloc,name='order',votes=VOTES,panel=PANEL,reason='continuity'):
    return t.issue_panel_order(name,case,alloc,reason,votes,panel,2,4)

@case
def gross_need():
    # Gross 5, stored 1. The required increase is 1 on remaining live need 4.
    t,x=family(commons(25,1,16),{'A':(person('a',5,0,0),)})
    flow=t.run_round(1,x).nodes['root'].flow
    return flow.step.reserve_draw==1 and flow.step.extraction==F(59,19) and flow.step.closing_stock==26, str(flow.step.extraction)

@case
def claim_retry():
    t,x=family(commons(),pair)
    doc=default_claims('A',x['A'].entities)[0]
    x['A']=replace(x['A'],claims=(doc,))
    t.run_round(1,x)
    x['A']=replace(x['A'],claims=(replace(doc,amount=F(1)),))
    try: t.run_round(1,x)
    except ValueError: return True,'refused changed claim'
    return False,'accepted changed claim on retry'

@case
def nested_orders():
    # Separate commons, each service needs one unit of each. Opposing orders.
    t=HolonTree(Holon('root',(Holon('mid',(Holon('A'),Holon('B')),commons(25)),),commons(21)))
    x={i:NodeRoundInput(es) for i,es in pair.items()}
    recognize(t,x)
    first=t.run_round(1,with_shock(with_shock(x,'root',F(-11,4)),'mid',F(-7,2)))
    assert got(first,'A','B')==(F(1,2),F(1,2))
    assert [t.state.nodes[k].commons.stock for k in ('mid','root')]==[25,21]
    for n,a,b in [('mid',1,0),('root',0,1)]:
        order(t,first.nodes[n].open_cases[0].case_id,{('A','a'):F(a),('B','b'):F(b)},n)
    rep=t.run_round(2,x)
    result=got(rep,'A','B')
    return sum(result)>0, str((result,[rep.nodes[n].panel_order_applied for n in ('mid','root')],rep.nodes['root'].flow.plan.preservation_capacity))

@case
def old_order():
    t,x=family(commons(25),pair)
    c=t.run_round(1,x).nodes['root'].open_cases[0].case_id
    order(t,c,{('A','a'):F(2),('B','b'):F(0)})
    two=t.run_round(2,with_shock(x,'root',F(-9,8)))
    assert not two.nodes['root'].open_cases and t.state.nodes['root'].commons.stock==25
    three=t.run_round(3,x)
    n=three.nodes['root']
    return n.panel_order_applied is None, str((c,n.open_cases[0].case_id,n.panel_order_applied,got(three,'A','B')))

@case
def decision_binding():
    def checkpoint(why):
        t,x=family(commons(25),pair)
        c=t.run_round(1,with_shock(x,'root',-1)).nodes['root'].open_cases[0].case_id
        order(t,c,{('A','a'):F(2),('B','b'):F(0)},reason=why)
        rep=t.run_round(2,x)
        assert rep.nodes['root'].panel_order_applied=='order'
        return t.checkpoint()
    return checkpoint('written finding one')!=checkpoint('written finding two'),'different panel reasons must change checkpoint'

@case
def recognition_binding():
    def checkpoint(ev):
        t=HolonTree(Holon('root',(Holon('A'),),commons()))
        x={'A':NodeRoundInput(pair['A'])}
        t.topology.nodes['root'].authority.review(('A','a'),P,'A/a:preservation',F(2),evidence(2,digest=ev),REVIEWERS,REVIEW_VOTES,0)
        t.run_round(1,x)
        return t.checkpoint()
    return checkpoint('1'*64)!=checkpoint('2'*64),'different evidence digests must change checkpoint'

@case
def rejected_first():
    a=SharedAuthority('root')
    first=a.review(('A','a'),P,'duty',F(2),evidence(2,False),REVIEWERS,REVIEW_VOTES,1)
    second=a.review(('B','b'),P,'duty',F(2),evidence(2),REVIEWERS,REVIEW_VOTES,2)
    try: a.appeal(('B','b'),P,'duty',F(2),evidence(2),REVIEWERS,REVIEW_VOTES,3)
    except ValueError as e:
        return not second.appeal_open_to_claimant,str((first.status.value,second.reason,second.appeal_open_to_claimant,str(e)))
    return True,'appeal available'

@case
def alternate_conflict():
    t,x=family(commons(25),pair)
    c=t.run_round(1,with_shock(x,'root',-1)).nodes['root'].open_cases[0].case_id
    votes=(PanelVote('P3',False,True,'a',True),PanelVote('P2',True))
    try:
        o=order(t,c,{('A','a'):F(2),('B','b'):F(0)},votes=votes,panel=PANEL|{'a'})
    except PermissionError: return True,'claimant excluded'
    return False,str(o.voters)

@case
def assignment_binding():
    def paid(move):
        a=EntityRoundInput('a','a',F(0),F(0),(
            AssignmentClaim('aa','archive',F(0),F(4),F(4)),
            AssignmentClaim('ab','translate',F(4),F(4),F(4))))
        t=HolonTree(Holon('root',(Holon('A'),Holon('B')),commons(64)))
        x={'A':NodeRoundInput((a,),claims=(default_claims('A',(a,))[0],)),
           'B':NodeRoundInput((person('b',0,4,0),))}
        recognize(t,x)
        if move:
            doc=x['A'].claims[0]
            x['A']=replace(x['A'],claims=(replace(doc,assignment_id='ab'),))
        return got(t.run_round(1,x),'A','B')
    base,moved=paid(False),paid(True)
    return moved==base,str((base,moved))

@case
def future_appeal():
    a=SharedAuthority('root')
    a.review(('A','a'),P,'duty',F(2),evidence(2),REVIEWERS,REVIEW_VOTES,1)
    from stage_b.verification import VerifierProfile
    a.appeal(('A','a'),P,'duty',F(3),evidence(3),[VerifierProfile(v) for v in ['X','Y']],[PanelVote(v,True) for v in ['X','Y']],5)
    docs=[SharedClaim('d','a','a',P,'duty',F(3))]
    amounts=[a.recognized_amounts('A',docs,i).get(('a',None),0) for i in [2,5]]
    return amounts==[2,3],str(amounts)

@case
def indivisible_partial_recognition():
    t,x=family(commons(),{'A':(person('a',2,0,0,True),)})
    x['A']=NodeRoundInput((person('a',4,0,0,True),))
    award=t.run_round(1,x).award('A','a')
    return award.preservation in (0,4),str(award)

@case
def partial_flag():
    t,x=family(commons(25),pair)
    rep=t.run_round(1,x)
    flags=[i for i,n in rep.nodes.items() if n.needs_retrospective_review]
    return bool(flags),str((flags,rep.nodes['root'].open_cases))

@case
def discretionary():
    def paid(w):
        t,x=family(commons(66),{'A':(person('a',2,0,w),),'B':(person('b',2,0,2),)})
        rep=t.run_round(1,x)
        return tuple(rep.award(i,i.lower()).surplus for i in 'AB')
    fair,large=paid(2),paid(200)
    return fair==(1,1) and large==(F(200,101),F(2,101)),str(('known limitation reproduced',fair,large))

if __name__=='__main__':
    names=sys.argv[2:] or list(checks)
    failures=0
    for name in names:
        ok,note=checks[name]()
        print('PASS' if ok else 'FAIL',name,note)
        failures+=int(not ok)
    sys.exit(int(failures>0))
