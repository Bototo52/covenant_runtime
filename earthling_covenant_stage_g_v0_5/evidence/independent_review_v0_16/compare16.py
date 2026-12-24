"""Matched tests of v0.16. The last family is a proposed cross-tier interpretation."""
from fractions import Fraction as F
from itertools import product
from collections import Counter
import csv,sys
from neighbors import compare
from ceilings import sibling
from tiers import change


def show(values):
    return ' '.join(map(str,values))


def rows():
    # An exception holds back h in one sibling. The outside claimant never changes.
    for supply,part,seq in product([F(i,5) for i in range(5,10)],[F(1,6),F(1,3),F(1,2)],['HB','BH']):
        share=supply/2
        withheld=part*share
        for bid in [share/2,share,F(1)]:
            for label in 'AZ':
                result=compare(label,seq,'both',supply,withheld,bid)
                assert result[4]==('hold','ordinary')
                target=(share-withheld,share,supply-withheld,withheld,withheld)
                yield ('hold before B' if label=='A' else 'hold after B',
                       (label,seq,supply,withheld,bid),target,(*result[0],*result[1:4]))
        for single in ['none','hold','other']:
            result=compare('A',seq,single,supply,withheld,share)
            h=withheld if single=='hold' else F(0)
            yield ('single or no order',(single,seq,supply,h),(share-h,share,supply-h,h,h),
                   (*result[0],*result[1:4]))

    # Both exceptions are individually affordable. At 4d the joint debit reaches
    # its threshold. The gate requires symmetric referral for conflicting ceilings.
    for debit,seq,overlap in product([F(i,20) for i in (2,3,4,5)],['AB','BA'],['A','B','both','neither']):
        for ratio in [F(7,2),F(4),F(9,2)]:
            low=ratio*debit
            high=6*debit
            _,paid,total,aside,referred=sibling(overlap,seq,low,high,cost=debit)
            different=overlap in ('A','B')
            block=different or (overlap=='both' and ratio<=4)
            if different:
                name='different limits, jointly tight' if ratio<=4 else 'different limits, ample'
            else:
                name='common limit'
            target=(1,1,2*debit,2,2) if block else (1-debit,1-debit,4*debit,0,0)
            yield name,(debit,seq,overlap,low,high),target,(*paid,total,len(aside),len(referred))

    # Both opening stocks are fixed in all three rounds. No physical recovery occurs.
    for h,b,rev,origin in product([F(5,4),F(3,2),F(7,4)],[F(1,10),F(1,4),F(2,5)],
                                   [False,True],['mid','root']):
        opposite='mid' if origin=='root' else 'root'
        for dest,done in [(None,False),(origin,False),(opposite,False),(opposite,True),(origin,True)]:
            got,late,_=change(origin,dest,b,done,h,rev)
            name='moved across tiers' if dest==opposite and not done else 'tier controls'
            yield name,(origin,dest,h,b,rev,done),(b if done else F(1,2),not done),(got,late)


if __name__=='__main__':
    count=Counter()
    with open(sys.argv[1],'w',newline='') as out:
        w=csv.writer(out)
        w.writerow(['family','parameters','expected','observed','match'])
        for name,parameters,target,actual in rows():
            ok=target==actual
            w.writerow((name,show(parameters),show(target),show(actual),ok))
            count[name,ok]+=1
    for key in sorted(count):print(*key,count[key])
    print('Total rows',sum(count.values()))
