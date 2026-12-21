"""Public-API scenarios for Gate v1.3. Run from the package root with PYTHONPATH=.

v0.9: `register` now also has A and B approve what they may lose when the loss is registered for the root, as the
review's README asks of its positive cases. A loss registered in A still gets no approval from B. `step` works out the
shock that brings the stock back to 21 instead of assuming 0.4 was held, because v0.9 holds nothing before the
loss is registered. v0.13: a panel with no part in the order raises the ceiling. v0.14: another registers the
loss.
The tests in test_v08_register.py and test_v08_approval.py are unchanged.
"""
from fractions import Fraction as F
from tests.stage_f_fixtures import APPEAL_VOTES, FRESH_VOTES, PANEL, REGISTRAR_VOTES, backed, commons, family, got, person, with_shock
from tests.test_gate_v13_loss_register import exc, place_order
from tests.test_stage_f_interactions import steady

NORMAL, LOW = F(6,5), F(7,10)
HOLD = F(2,5)

def setup():
    tree, x = family(commons(21), {n:(person(n.lower(), 2, 0, 0),) for n in "AB"})
    first = tree.run_round(1, with_shock(x, "root", F(-11,4)))
    assert got(first,"A","B") == (F(1,2),F(1,2))
    return tree, x, first

def register(t, lid="winter", cap=NORMAL, doc="d1", scope="root", end=6, units="preservation_units", start=2):
    rec = t.register_loss(lid, cap, units, "one winter loss", (doc,), start, scope, "lab", True,
                          REGISTRAR_VOTES, PANEL, last_round=end)
    if scope == "root":
        backed(t, exc(cap, doc, lid), "root")
    return rec

def place(t,first,r=2,lid="winter",cap=NORMAL,doc="d1",last=None,terms=None):
    return place_order(t, first, "root", terms or {"A":F(3,5)}, exc(cap,doc,lid),
                       first=r,last=last or r,name=f"o{r}")

def step(t, x, rnd):
    inp = steady(t, x, rnd, "root")
    rep = t.run_round(rnd,inp)
    assert rep.nodes["root"].flow.step.opening_stock == 21
    assert t.run_round(rnd,inp) is rep and not t.problems(t.checkpoint())
    return rep

def documents(mode):
    t,x,first = setup()
    if mode in ("registered","known","missing_after","unknown_after"):
        register(t)
    rows=[]
    for r in (2,3,4):
        doc = "d1" if mode in ("known","late_registration") else f"d{r-1}"
        lid = "winter"
        if mode=="known" or mode=="missing" or (mode=="missing_after" and r==4):
            lid=None
        if mode=="unknown_after" and r==4:
            lid="not-registered"
        if mode=="late_registration":
            if r==4:
                register(t,start=r)
            lid=None
        place(t,first,r,lid,doc=doc)
        rep=step(t,x,r)
        rows.append((rep.nodes["root"].kept_back,t.loss_usage("winter")))
    return rows

def amendment(mode):
    t,x,first=setup()
    register(t,cap=LOW)
    place(t,first,cap=LOW,last=5)
    before=step(t,x,2)
    if mode!="control":
        eff={"current":3,"future":5,"past":1}[mode]
        t.amend_loss_ceiling("winter",NORMAL,"revised forecast",FRESH_VOTES,PANEL,round_num=eff)
    after=step(t,x,3)
    return (before.nodes["root"].kept_back, after.nodes["root"].kept_back,t.loss_usage("winter"))

def shortened():
    t,x,first=setup()
    register(t,cap=F(2))
    place(t,first,cap=F(2),last=5)
    step(t,x,2)
    t.amend_loss_ceiling("winter",F(2),"end after round three",APPEAL_VOTES,PANEL,
                         round_num=3,last_round=3)
    step(t,x,3)
    rep=step(t,x,4)
    return t.losses["winter"].last_round,rep.nodes["root"].kept_back,t.loss_usage("winter")

def scope(ordered):
    t,x,first=setup()
    register(t,scope="A")
    if ordered:
        # A's registered loss, root order, no separate authorization for B.
        place(t,first,terms={"A":F(1,2),"B":F(1,10)})
    rep=step(t,x,2)
    return got(rep,"A","B"), t.loss_usage("winter")

if __name__=="__main__":
    for mode in ("registered","known","missing","missing_after","unknown_after","late_registration"):
        rows = documents(mode)
        print(mode,"holds", [str(h) for h,_ in rows],"physical total", sum(h for h,_ in rows),
              "winter account",rows[-1][1])
    for mode in ("control","current","future","past"):
        try:
            print(mode,"holds in rounds 2, 3 and total",list(map(str,amendment(mode))))
        except ValueError as err:
            print(mode,"refused:",err)
    print("shortened: last round, round 4 hold and total",list(map(str,shortened())))
    for ordered in (False,True):
        print("root order",ordered,"(A, B) and usage",scope(ordered))

def attestation(use_order, attester='lab', doc='d2'):
    from dataclasses import replace
    t,x,first=setup()
    register(t)
    try:
        if use_order:
            exception=replace(exc(NORMAL,doc,'winter'),attested_by=attester)
            place_order(t,first,'root',{'A':F(3,5)},exception)
        else:
            t.attach_loss_evidence('winter',doc,attester,True,APPEAL_VOTES,PANEL)
    except (PermissionError, ValueError) as err:
        outcome=type(err).__name__
    else:
        outcome="accepted"
    rep=step(t,x,2)
    return outcome,t.losses['winter'].evidence_digests,rep.nodes['root'].kept_back

def child_scope(use_order):
    t,x=family(commons(100), {n:(person(n.lower(),2,0,0),) for n in 'AB'},
               {n:commons(21) for n in 'AB'})
    first=t.run_round(1,with_shock(with_shock(x,'A',F(-11,4)),'B',F(-11,4)))
    register(t,scope="A")
    if use_order:
        place_order(t,first,'B',{'B':F(3,5)},exc(NORMAL,'d1','winter'))
    rep=t.run_round(2,x)
    return got(rep,'A','B'), t.loss_usage("winter")

if __name__=='__main__':
    for attester,doc in [('lab','d2'),('P3','d2'),('lab','')]:
        for route in (False,True):
            print("attested by",attester,"doc",repr(doc),"via order",route,attestation(route,attester,doc))
    for b in (False,True):
        print("B order",b,"(A, B) and usage",child_scope(b))
