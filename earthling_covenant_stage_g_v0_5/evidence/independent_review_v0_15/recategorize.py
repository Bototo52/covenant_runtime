"""Does an uninterrupted deficit retain the deadline when its classification changes?"""
from fractions import Fraction as F
from tests.stage_f_fixtures import person,family,commons,with_shock,NodeRoundInput,got,PANEL,VOTES,APPEAL_VOTES,review_cuts
from stage_f.holon import SHORTAGES,CaseKind

def run(before=3,after=4,review=False,new=True):
    t,_=family(commons(21),{i:(person(i.lower(),4,0,0),) for i in 'AB'})
    def pay(r,d):
        x={n:NodeRoundInput((person(n.lower(),d,0,0),)) for n in 'AB'}
        rep=t.run_round(r,with_shock(x,'root',F(-11,4)))
        assert not t.problems(t.checkpoint())
        return (next(c.case_id for c in rep.nodes['root'].open_cases if c.kind in SHORTAGES),
                got(rep,'A','B'),rep.nodes['root'].panel_order_applied)
    amounts={('A','a'):F(9,10),('B','b'):F(1,10)}
    first=pay(1,before)
    t.issue_panel_order('old',first[0],amounts,'division',VOTES,PANEL,2,7)
    second=pay(2,after)
    if review:review_cuts(t)
    if new:t.issue_panel_order('new',second[0],amounts,'division',APPEAL_VOTES,PANEL,3,7)
    third=pay(3,after)
    pending=[(c.case_id,late) for c,late in t.review_queue() if c.kind is CaseKind.REALLOCATION_CUT]
    return first,second,third,pending
if __name__=='__main__':
    for i in (3,4):
        for j in (3,4):print(i,j,run(i,j))
    print('threshold control',run(F(15,4),F(15,4)))
    print('threshold plus one millionth per claimant',run(F(15,4), F(15,4)+F(1,1000000)))
