"""Pay the same two recognized claimants under nested, continuously scarce commons.
The depth-1 arm keeps all decisions at the root. No tier recovers in any arm.
"""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.holon import CaseKind, SHORTAGES
from tests.stage_f_fixtures import (Holon, HolonTree, NodeRoundInput, person, recognize, commons,
                                    got, with_shock, review_cuts)
import csv, sys


def rounds(depth,mode,stop=11):
    keys=[f'level{i}' for i in range(depth)]
    caps={n:1+F(i,20) for i,n in enumerate(keys)}
    kids=(Holon('A'),Holon('B'))
    for node in reversed(keys):
        kids=(Holon(node,kids,commons(20+caps[node])),)
    tree=HolonTree(kids[0])
    data={n:NodeRoundInput((person(n.lower(),2,0,0),)) for n in 'AB'}
    recognize(tree,data)
    for n,h in caps.items():
        data=with_shock(data,n,1-(19+h)*F(3,16))
    for r in range(1,stop+1):
        target=''
        if r>=2:
            if mode=='reviewed':
                review_cuts(tree)
            target=keys[(r-2)%depth] if mode!='fixed' else keys[0]
            tree.issue_panel_order(f'o{r}',cases[target],{('A','a'):F(9,10),('B','b'):F(1,10)},
                                   'temporary division',tuple(PanelVote(n,True) for n in 'MN'),
                                   set('MNOPQR'),r,r)
        report=tree.run_round(r,data)
        if r==1:
            cases={n:next(c.case_id for c in report.nodes[n].open_cases if c.kind in SHORTAGES) for n in keys}
        assert tree.run_round(r,data) is report and not tree.problems(tree.checkpoint())
        for n in keys:
            node=report.nodes[n]
            assert node.flow.step.opening_stock==20+caps[n]
            assert node.flow.plan.shortfall>0 and node.flow.step.extraction==1
            assert any(c.case_id==cases[n] for c in node.open_cases)
        late=any(c.kind==CaseKind.REALLOCATION_CUT and c.node_id=='B' and overdue
                 for c,overdue in tree.review_queue())
        a,b=got(report,'A','B')
        yield (depth,mode,r,target,a,b,late,report.nodes[target].panel_order_applied if target else '')


if __name__=='__main__':
    with open(sys.argv[1],'w',newline='') as out:
        w=csv.writer(out)
        w.writerow(['depth','mode','round','issuing_level','A','B','overdue_for_B','applied'])
        for depth in [1,2,3,5,10]:
            for mode in ['fixed','rotate','reviewed']:
                events=list(rounds(depth,mode))
                w.writerows(events)
                print(depth,mode,'B total in rounds 2-11',sum(e[5] for e in events[1:]),
                      'cuts while overdue',sum(e[5]<F(1,2) and e[6] for e in events))
