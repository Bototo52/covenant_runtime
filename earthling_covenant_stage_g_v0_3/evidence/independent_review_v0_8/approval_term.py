"""Two verified claimants sharing 2 units. No pending surplus can remain after paying B."""
from fractions import Fraction as F
from tests.test_stage_f_interactions import Refusals, LATER, LATER_VOTES, W, steady
from tests.stage_f_fixtures import REVIEWERS, REVIEW_VOTES, got, evidence

def example(new, independent=True, through=1, new_end=9):
    fixture=Refusals()
    tree,a,x=fixture.start(through=through)
    a.review(("B","b"),W,"B/b:request",F(2),evidence(2),REVIEWERS,REVIEW_VOTES,0,valid_through=10)
    if new is not None:
        d=a.appeal(*fixture.KEY,F(4),evidence(new,independent),LATER,LATER_VOTES,1,valid_through=new_end)
        status,reason=d.status.value,d.reason
    else:
        status,reason='none',''
    payments=[]
    for r in [1,2]:
        inputs=steady(tree,x,r,'root')
        rep=tree.run_round(r,inputs)
        payments.append(got(rep,"A","B"))
        assert tree.run_round(r,inputs) is rep and not tree.problems(tree.checkpoint())
    return payments,status,reason

if __name__=='__main__':
    for new,ind in [(None,True),(0,False),(0,True),(F(1,4),True),(1,True),(2,True)]:
        p,s,r=example(new,ind)
        print('Support',new,'independent',ind,'awards in rounds 1 and 2',[[str(v) for v in row] for row in p],s,r)
