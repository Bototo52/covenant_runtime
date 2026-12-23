"""Stage F v0.11. Public-API examples. Run from the extracted release with PYTHONPATH=."""
from dataclasses import replace
from authority_cases import (F,Vote,REG,MEMBERS,APPROVAL_VOTES,APPEAL_VOTES,CAP,CUT,PLAIN,
                             base,approve,run,outcome,place_order,exc,CaseKind,got)
EXTRA=(Vote("P9",True),Vote("P10",True))
ALL=MEMBERS | {"P9","P10","lab2"}
LOW=F(7,10)

def ceiling(panel,when="after",role="yes",start=3):
    """Two 0.4 cuts against 0.7. Only an effective ceiling increase permits the second cut."""
    t,x,first=base()
    t.amend_loss_ceiling('winter',LOW,"initial lower estimate",REG,ALL,2)
    def raise_cap():
        if panel is None:
            return
        votes=panel
        if role=="no":
            votes=EXTRA+(Vote('P5',False),)
        if role=="alternate":
            votes=EXTRA+(Vote('other',False,True,'P5',False),)
        t.amend_loss_ceiling('winter',CAP,"revised loss",votes,ALL,start)
    if when=='before':
        raise_cap()
    approve(t)
    place_order(t,first,'root',CUT,exc(LOW,'d1','winter'),first=2,last=4)
    r2=run(t,x,2,True)
    assert outcome(t,r2)==('1/2','1/10','2/5')
    if when=='after':
        raise_cap()
    r3=run(t,x,3)
    return outcome(t,r3),r3.nodes['root'].panel_order_set_aside

def evidence(doc,src,early=False):
    """First two recorded pairs are (d1,lab) and (d2,lab2)."""
    t,x,first=base()
    t.attach_loss_evidence('winter','d2','lab2',True,EXTRA,ALL)
    if not early:
        approve(t)
    previous=t.losses['winter']
    if doc is not None:
        t.attach_loss_evidence('winter',doc,src,True,APPROVAL_VOTES,ALL)
    current=t.losses['winter']
    if early:
        try: approve(t)
        except PermissionError: pass
    place_order(t,first,'root',CUT,exc(CAP,'d1','winter'))
    r=run(t,x)
    return outcome(t,r),current.digest!=previous.digest,'P5' in current.seats,t.checkpoint().head_hash

def sponsor(person,child='B',when=2,plain=False):
    t,x,first=base()
    def inputs(r):
        if r<when or person is None:
            return x
        return {**x,child:replace(x[child],sponsors={child.lower():person})}
    approve(t)
    place_order(t,first,'root',PLAIN if plain else CUT,None if plain else exc(CAP,'d1','winter'),
                first=2,last=4)
    tracks=[]
    for r in (2,3):
        inp=inputs(r)
        rep=run(t,inp,r,r==2 and (person is None or when>2) and not plain)
        tracks.append((str(got(rep,'A','B')[1]),str(rep.nodes['root'].kept_back),
                       person in t.state.participants[child],rep.nodes['root'].panel_order_set_aside))
        if r==2 and when==2 and not plain: break
    return tracks

if __name__=="__main__":
    for panel in (None, EXTRA, APPROVAL_VOTES):
        for w in ('before','after'):
            print('ceiling voters',None if panel is None else [v.member_id for v in panel],w,ceiling(panel,w))
    for role in ('no','alternate'):
        print('ceiling P5',role,ceiling(APPROVAL_VOTES,role=role))
    for doc,src in ((None,None),('d1','lab'),('d2','lab2'),('d2','lab'),('d1','lab2'),('d3','lab2')):
        print('evidence',doc,src,evidence(doc,src))
    for p in (None,'independentSponsor','P1','P3','P5','P7','lab','clinic'):
        print('sponsor at round 2',p,sponsor(p))
        print('sponsor at round 3',p,sponsor(p,when=3))
    print('ordinary order, sponsor P1',sponsor('P1',plain=True))
