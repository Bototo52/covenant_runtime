"""Independent Stage F examples, using the release's public APIs and fixture constructors."""
from dataclasses import replace
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.holon import CaseKind as Kind
from tests.stage_f_fixtures import family,commons,person,got,with_shock
from tests.test_gate_v13_loss_register import exc
H=F(1,2)
ROSTER=set('ABCDEFGHIJKLMNOPQRSTUVWXYZ')|{'P1','P2','P3','P4','lab','clinic'}
PLAIN={('A','a'):F(9,10),('B','b'):F(1,10)}
EXC={('A','a'):H,('B','b'):F(1,10)}
def votes(names):return tuple(PanelVote(n,True) for n in names)
def world():
    t,x=family(commons(21),{n:(person(n.lower(),2,0,0),) for n in 'AB'})
    first=t.run_round(1,with_shock(x,'root',F(-11,4)))
    assert got(first,'A','B')==(H,H)
    return t,x,first.nodes['root'].open_cases[0].case_id
def register(t,cap=5):
    t.register_loss('loss',F(cap),'units','loss',('d1',),2,'A','lab',True,votes('UV'),ROSTER,last_round=20)
    t.approve_effect('loss','B',{('B','b'):F(2,5)},'necessary','clinic',True,votes('YZ'),ROSTER,2,20)
def order(t,case,name,first=2,last=9,people='MN',terms=PLAIN,exception=None,extra=()):
    return t.issue_panel_order(name,case,terms,'continuity',votes(people)+extra,ROSTER,first,last,exception)
def active(t,kind):
    return [(c,late) for c,late in t.review_queue() if c.kind is kind]
def settle(t,x,r,exception=False):
    # Compute the exact closing shock that returns root stock to 21 regardless of whether an exception held or waited.
    from stage_f.holon import NodeRoundInput
    trial=t._prepare(r,{n:x.get(n,NodeRoundInput()) for n in t.topology.order},'trial','trial').report
    step=trial.nodes['root'].flow.step
    data=with_shock(x,'root',step.opening_stock-step.post_extraction_stock-step.growth)
    rep=t.run_round(r,data)
    assert rep.nodes['root'].flow.step.opening_stock==21
    assert t.run_round(r,data) is rep and not t.problems(t.checkpoint())
    return str(got(rep,'B')[0]),rep.nodes['root'].panel_order_applied
def history(mode,until=6):
    t,x,c=world()
    order(t,c,'old',last=9)
    if mode in ('withdraw','lapse','expire'):
        order(t,c,'new',last=3,people='ST',terms={('A','a'):F(4,5),('B','b'):F(1,5)})
    out=[]
    for r in range(2,until+1):
        inputs=x
        if r==3 and mode=='withdraw':
            t.withdraw_order('new','withdrawn',votes('ST'),ROSTER)
        if r==3 and mode=='lapse':
            inputs={**x,'B':replace(x['B'],sponsors={'b':'S'})}
        if r>2 and mode=='rename':
            order(t,c,f'clone{r}',first=r,last=9)
        if r>2 and mode=='review':
            for cut,_ in active(t,Kind.REALLOCATION_CUT):
                t.complete_review(cut.case_id,'reviewed',votes('QR'),ROSTER)
        payment,used=settle(t,inputs,r)
        pending=active(t,Kind.REALLOCATION_CUT)
        out.append((payment,used,any(late for _,late in pending)))
    return out
def referral(sponsor_round=3,holon='A',actor='S'):
    t,x=family(commons(100),{n:(person(n.lower(),2,0,0),) for n in 'AB'},{n:commons(21) for n in 'AB'})
    def rnd(r):
        data={**x,holon:replace(x[holon],sponsors={holon.lower():actor})} if r==sponsor_round else x
        rep=t.run_round(r,with_shock(with_shock(data,'A',F(-11,4)),'B',F(-11,4)))
        assert got(rep,'A','B')==(1,1)
        assert not t.problems(t.checkpoint())
        return rep
    first=rnd(1)
    cap=F(2,5)
    t.register_loss('loss',cap,'units','loss',('d1',),2,'A','lab',True,votes('UV'),ROSTER,last_round=8)
    order(t,first.nodes['B'].open_cases[0].case_id,'o',last=2,terms={('B','b'):F(3,5)},exception=exc(cap,'d1','loss'))
    rep=rnd(2)
    assert 'ceiling' in rep.nodes['B'].panel_order_set_aside
    rnd(3)
    case=active(t,Kind.ORDER_SET_ASIDE)[0][0]
    assert case.node_id=='B'
    if sponsor_round==3:assert actor in t.state.participants[holon]
    try:
        t.complete_review(case.case_id,'upheld',votes('SQ'),ROSTER)
    except PermissionError:
        assert active(t,Kind.ORDER_SET_ASIDE)
        return 'refused'
    assert not active(t,Kind.ORDER_SET_ASIDE)
    return 'closed'
if __name__=='__main__':
    for mode in ['same','review','rename','withdraw','lapse','expire']:
        print(mode,history(mode))
    for args in [(2,'A','S'),(3,'A','S'),(3,'B','S'),(3,'A','T')]:
        print('sponsor round, holon, id',args,'review S+Q',referral(*args))

def registrar(who='UV',confirms=None,accepts=None,second=False,registrars='UV',doc='d2',source='T'):
    t,x,c=world()
    t.register_loss('loss',F(5),'units','loss',('d1',),2,'A','lab',True,votes(registrars),ROSTER,last_round=8)
    t.approve_effect('loss','B',{('B','b'):F(2,5)},'necessary','clinic',True,votes('YZ'),ROSTER,2,8)
    if confirms:
        t.amend_loss_ceiling('loss',F(5),'confirmed',votes(confirms),ROSTER,2)
    if accepts:
        t.attach_loss_evidence('loss',doc,source,True,votes(accepts),ROSTER)
    before=(t.checkpoint(),dict(t.losses),tuple(t.orders))
    e=exc(5,'d1','loss')
    if second:
        e=replace(e,review_votes=votes(who),review_panel=ROSTER)
    try:
        order(t,c,'o',last=2,people='KL' if second else who,terms=EXC,exception=e)
    except PermissionError:
        assert before==(t.checkpoint(),t.losses,tuple(t.orders))
    return settle(t,x,2)

def renew(excused,mode,end=7):
    """Hold the people and terms fixed. Compare a continuing order with a series of one-round orders."""
    t,x,c=world()
    if excused:register(t)
    rows=[]
    for r in range(2,end+1):
        if mode=='review':
            for cut,_ in active(t,Kind.WITHHELD if excused else Kind.REALLOCATION_CUT):
                t.complete_review(cut.case_id,'reviewed',votes('QR'),ROSTER)
        if r==2 or mode=='roll':
            order(t,c,'o'+str(r),first=r,last=r if mode=='roll' else end,
                  terms=EXC if excused else PLAIN,exception=exc(5,'d1','loss') if excused else None)
        held=excused and (mode!='single' or r<=3)
        b,used=settle(t,x,r,held)
        queue=active(t,Kind.WITHHELD if excused else Kind.REALLOCATION_CUT)
        rows.append((r,b,used,any(late for _,late in queue),str(t.loss_usage('loss')) if excused else '0'))
    return rows

if __name__=='__main__':
    for who,confirm,evidence,regs in [('UV',None,None,'UV'),('UV','QR',None,'UV'),('UV','QR','QR','UV'),
                                        ('UV','QR','QR','UVQR'),('MN',None,None,'UV')]:
        for second in (False,True):
            print('registrars, order seats, confirm, accept, second?',regs,who,confirm,evidence,second,registrar(who,confirm,evidence,second,regs))
    for e in [False,True]:
        for m in ['single','review','roll']:
            print('exception?',e,m,renew(e,m))
