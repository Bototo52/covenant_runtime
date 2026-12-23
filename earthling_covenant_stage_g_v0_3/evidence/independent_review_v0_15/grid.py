"""Fresh matched probes for Amendment 3. Produces observations, including intentional negative results."""
from fractions import Fraction as F
from itertools import product
import csv,sys
from collections import Counter
import joint,recategorize,referrals

def rows():
    # The root alone directs 1-c, 1/2, c. The inner holon alone directs b each before redistribution.
    # In the joint result B receives b + (2-b)(1/2-b)/(5-b) without deadline enforcement.
    for y in range(1,10):
        for z in range(20-y,20):
            b,c=F(y,20),F(z,20)
            for exact in (True,False):
                for mode,review in [('',False),('r',False),('m',False),('rm',True),('rm',False)]:
                    second,third,panels,queue=joint.run(mode,True,review,b,c,exact)
                    exposed=b+(2-b)*(F(1,2)-b)/(5-b)
                    assert second[1]==exposed and sum(third)==F(3,2)
                    late=any(l and n.startswith('B:reallocation_cut:') for n,l,_ in queue)
                    assert late!=review
                    scenario=('pair reviewed' if review else 'pair overdue') if mode=='rm' else 'control '+(mode or 'ordinary')
                    target=exposed if review else F(1,2)
                    yield scenario,(b,c,exact),target,third[1]
    for h,r,when in product('AB',['member','alternate','dissent'],[(2,),(3,),(4,),()]):
        result,case=referrals.run(h,when,r)
        assert case.last_round==3
        yield 'stake only during repeat' if when==(3,) else 'stake controls',(h,r,when),'refused' if when else 'closed',result
    for h in 'AB':
        yield 'no repeated referral',h,'closed',referrals.run(h,repeat=False)[0]
    # 15/4 is the per-claim breakpoint at the pilot maximum aggregate flow of 7.5.
    for a,d in product([F(3),F(7,2),F(15,4),F(19,5),F(4)], repeat=2):
        for reviewed,new in [(True,True),(False,False),(False,True)]:
            first,second,third,pending=recategorize.run(a,d,reviewed,new)
            assert first[1][1]==F(1,2) and second[1][1]==F(1,10)
            switch=first[0]!=second[0]
            assert switch==((a>F(15,4))!=(d>F(15,4)))
            assert any(late for _,late in pending)!=reviewed
            name='classification changed' if new and not reviewed and switch else 'classification controls'
            yield name,(a,d,reviewed,new),F(1,10) if reviewed else F(1,2),third[1][1]

if __name__=='__main__':
    n=Counter()
    with open(sys.argv[1],'w',newline='') as f:
        w=csv.writer(f)
        w.writerow(['scenario','settings','expected','observed','matches'])
        for name,settings,want,got in rows():
            w.writerow((name,settings,want,got,want==got))
            n[name,want==got]+=1
    for k,v in sorted(n.items()): print(*k,v)
    print('total', sum(n.values()))
