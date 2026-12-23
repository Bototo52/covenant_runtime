"""Test a refused increase with and without an intervening, unsupported reassessment."""
from fractions import Fraction as F
from stage_f.recognition import SharedAuthority, SharedClaim, surplus_waiting_by_obligation
from stage_b.models import NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from tests.stage_f_fixtures import evidence

def panel(a,b):
    return [VerifierProfile(n) for n in (a,b)], [PanelVote(n,True) for n in (a,b)]

def fresh(failed_reassessment, when, refused=True, amount=3):
    a=SharedAuthority("root")
    key=(("A","a"),NeedClass.DISCRETIONARY,"duty")
    first=a.review(*key,F(1),evidence(1),*panel("R1","R2"),1,valid_through=3)
    assert first.amount==1
    if refused:
        d=a.appeal(*key,F(3),evidence(1,False),*panel("R3","R4"),2,valid_through=5)
        assert d.status.value=="refused"
    if failed_reassessment:
        d=a.reassess("duty",evidence(0,False),*panel("R5","R6"),3)
        assert d.status.value=="refused" and d.reassessment
    claim=SharedClaim("filing","a","a",key[1],key[2],F(amount))
    waiting=surplus_waiting_by_obligation([a],"A",[claim],when)
    try:
        d=a.review(*key,F(amount),evidence(amount),*panel("R7","R8"),when,valid_through=9)
    except ValueError as err:
        return waiting,"blocked",str(err)
    return waiting,d.status.value,d.amount

if __name__=="__main__":
    for r in (4,5,6):
        for refused, failed in ((False,False),(True,False),(True,True)):
            print("round",r,"increase refused",refused,"failed reassessment",failed, fresh(failed,r,refused))
