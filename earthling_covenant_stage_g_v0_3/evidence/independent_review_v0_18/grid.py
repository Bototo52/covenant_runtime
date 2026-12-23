"""Run from the candidate root. Exit 1 if any proposed joint referral disagrees."""
import csv,sys
from collections import Counter
from fractions import Fraction as F
from probe_branches import run
def main(path):
    result=Counter()
    with open(path,'w',newline='') as f:
        w=csv.writer(f)
        w.writerow('outside seq limit overlap A B C used applied referred expected_referrals matches'.split())
        for outside in 'ABC':
            inside=''.join(n for n in 'ABC' if n!=outside)
            for seq in ('ABC','CBA','ABCM','MCBA','BMAC','CAMB'):
                for limit,amend in ([(F(i,10),None) for i in (9,10,11,12,13)]+
                                    [(F(13,10),n) for n in 'ABC']):
                    paid,used,applied,refs=run(seq,limit,inside,outside,amend)
                    refused=bool(amend) or limit<=F(6,5)
                    expect_refs=tuple('ABC') if refused else ()
                    status=(paid==((1,)*3 if refused else (F(4,5),)*3) and
                            used==(F(3,5) if refused else F(6,5)) and
                            refs==expect_refs and
                            applied==(() if refused else tuple('ABC'))+(('mid',) if 'M' in seq else ()))
                    group='mixed' if amend else str(limit)
                    result[('parent' if 'M' in seq else 'no-parent',group,status)]+=1
                    w.writerow((outside,seq,str(limit),amend or '-',*map(str,paid),used,
                                '+'.join(applied),'+'.join(refs),'+'.join(expect_refs),status))
    for k,v in sorted(result.items()): print(*k,v)
    bad=sum(v for k,v in result.items() if not k[2])
    print('Total',sum(result.values()),'mismatches',bad)
    return bool(bad)
if __name__=='__main__':sys.exit(main(sys.argv[1]))
