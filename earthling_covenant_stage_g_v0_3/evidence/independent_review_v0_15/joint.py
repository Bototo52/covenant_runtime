from fractions import Fraction as F
from stage_b.verification import PanelVote
from tests.stage_f_fixtures import Holon,HolonTree,NodeRoundInput,person,recognize,commons,got,with_shock

def run(mode='rm',prior=True,review=False,b=F(1,5),c=F(4,5),exact=True):
    tree=HolonTree(Holon('root',(Holon('mid',(Holon('A'),Holon('B')),commons(F(43,2))),Holon('C')),commons(F(43,2))))
    x={n:NodeRoundInput((person(n.lower(),2,0,0),)) for n in 'ABC'}
    recognize(tree,x)
    def settle(r,u):
        q=u-(F(43,2)-u)*F(3,16)
        y=with_shock(with_shock(x,'root',F(-9,4)),'mid',q)
        rep=tree.run_round(r,y)
        assert not tree.problems(tree.checkpoint())
        return rep
    first=settle(1,F(1))
    assert got(first,*'ABC')==(F(1,2),)*3
    def votes(s):return tuple(PanelVote(n,True) for n in s)
    def order(node,oid,amt,r,people):
        tree.issue_panel_order(oid,first.nodes[node].open_cases[0].case_id,
                   {(k,k.lower()):v for k,v in zip('ABC',amt)},'preservation',votes(people),set('MNOPQRSTUV'),r,r)
    assert 1-c <= b < F(1,2) and c <= 1
    extra=(F(1,2)-b)/(5-b)
    previous=(1-c+(1+c)*extra,b+(2-b)*extra,c+(2-c)*extra)
    if not exact:previous=(F(1,2),previous[1],1-previous[1])
    if prior:order('root','initial',previous,2,'MN')
    second=settle(2,sum(previous[:2]) if prior else F(1))
    assert got(second,*'ABC')==(previous if prior else (F(1,2),)*3)
    if prior:
        for case,_ in tree.review_queue():
            if case.kind.value=='reallocation_cut' and (review or case.node_id=='A'):tree.complete_review(case.case_id,'reviewed',votes('ST'),set('MNOPQRSTUV'))
    if 'r' in mode:order('root','new-root',(F(3,2)-c-F(1,2),F(1,2),c),3,'OP')
    if 'm' in mode:order('mid','new-mid',(b,b),3,'UV')
    rep=settle(3,F(1))
    return got(second,*'ABC'),got(rep,*'ABC'),[(rep.nodes[n].panel_order_applied,rep.nodes[n].panel_order_set_aside) for n in ('root','mid')],[(case.case_id,late,case.causes) for case,late in tree.review_queue()]
if __name__=='__main__':
    for m in ('','r','m','rm'):print(m,run(m))
    print('reviewed',run(review=True))
