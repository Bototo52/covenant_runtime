"""Identical referrals on consecutive rounds with a temporary change of sponsor."""
from dataclasses import replace
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import family,commons,person,got,with_shock
from tests.test_gate_v13_loss_register import exc

def run(who='A',when=(3,),role='member',repeat=True,early=False):
    t,x=family(commons(100),{n:(person(n.lower(),2,0,0),) for n in 'AB'},{n:commons(21) for n in 'AB'})
    roster=set('MNOPQRSTUVWXYZ')
    def votes(ids):return tuple(PanelVote(n,True) for n in ids)
    def rnd(r):
        data={**x,who:replace(x[who],sponsors={who.lower():'S'})} if r in when else x
        rep=t.run_round(r,with_shock(with_shock(data,'A',F(-11,4)),'B',F(-11,4)))
        assert got(rep,'A','B')==(1,1)
        assert not t.problems(t.checkpoint())
        if r in when:assert 'S' in t.state.participants[who]
        return rep
    first=rnd(1)
    cap=F(2,5)
    t.register_loss('loss',cap,'units','loss',('d1',),2,'A','lab',True,votes('UV'),roster,last_round=8)
    t.issue_panel_order('o',first.nodes['B'].open_cases[0].case_id,{('B','b'):F(3,5)},'continuity',votes('MN'),
                        roster,2,3 if repeat else 2,exc(cap,'d1','loss'))
    def referral():return next(c for c,_ in t.review_queue() if c.kind==CaseKind.ORDER_SET_ASIDE)
    two=rnd(2).nodes['B'].panel_order_set_aside
    assert 'ceiling' in two
    if early:t.complete_review(referral().case_id,'first review',votes('OP'),roster)
    three=rnd(3).nodes['B'].panel_order_set_aside
    assert (three==two) if repeat else (three is None)
    rnd(4)
    try:case=referral()
    except StopIteration:return 'no review queued',None
    seat={'member':votes('SQ'),'alternate':votes('QR')+(PanelVote('T',False,True,'S',True),),
          'dissent':votes('QR')+(PanelVote('S',False),)}[role]
    try:t.complete_review(case.case_id,'reviewed',seat,roster)
    except PermissionError:return 'refused',case
    return 'closed',case
if __name__=='__main__':
    for w in 'AB':
        for when in [(2,),(3,),(4,),()]:
            print(w,when,*run(w,when))
        print('earlier review',run(w,early=True))
