"""Fixture-specific physical attribution, using Python's standard library."""
import csv
import itertools
from pathlib import Path
from fractions import Fraction as F
import argparse

B = F(3, 4)
KEYS = ('hold','h','r')
MEASURES = ('holder','receiver','extraction','kept_back','exception_cost','loss','realloc')
def settings():
    for i,j,k in itertools.product(range(2,6),range(9),range(6,9)):
        if j+k <= 12:
            yield (F(i,8),F(j,8),F(k,8))

def predict(hold,h,r):
    # Matched two-claimant fixture only. Quotas are in [0,1] and r >= B.
    seed = min(h, hold)
    total = max(hold+B, seed+r)
    remainder = total - seed - r
    a = max(total-1, seed + remainder*(hold-seed)/(hold-seed+2-r))
    b = total-a
    lost = 2*B-total
    transfer = b-B
    if not (0 <= a <= hold and B <= b <= 1 and lost >= 0 and B-a == lost+transfer):
        raise ArithmeticError("fixture outside assumptions")
    return dict(zip(KEYS+MEASURES, (hold,h,r,a,b,total,lost,lost,lost,transfer)),
                applied="A+root", problems=0, bad="")

def solo(h,r):
    # A cannot get less than 1/2 here because B has a local limit of 1.
    return B - max(F(1,2),h+(2*B-h-r)*(2-h)/(4-h-r))

def write(path,rows):
    with open(path,'w',newline='',encoding='utf-8') as fh:
        w=csv.DictWriter(fh,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def check(rows):
    ref={key:predict(*key) for key in settings()}
    seen=set()
    failures,over,under,unused,solo_fit=0,0,0,0,0
    for row in rows:
        key=tuple(F(row[k]) for k in KEYS)
        if key not in ref or key in seen:
            raise ValueError(f"unexpected or duplicate setting {key}")
        seen.add(key)
        expected=ref[key]
        actual={k:F(row[k]) for k in MEASURES}
        issues=[k for k in MEASURES if actual[k]!=expected[k]]
        if row["applied"]!="A+root" or int(row["problems"])!=0:
            issues.append("application or audit")
        err=actual["realloc"]+actual["exception_cost"]-(B-actual["holder"])
        over+=err>0
        under+=err<0
        unused+=actual["receiver"]==B and actual["realloc"]>0
        solo_fit+=actual["realloc"]==solo(*key[1:])
        if issues:
            failures+=1
            print(" ".join(map(str,key)),",".join(issues), "recorded transfer",actual["realloc"],
                  "expected",expected["realloc"],"attribution error",err)
    if set(ref)!=seen:
        raise ValueError(f"missing {len(set(ref)-seen)} settings")
    print(f"rows={len(seen)} mismatches={failures} over={over} under={under} "
          f"positive_transfer_without_gain={unused} matches_parent_alone={solo_fit}")
    return failures

def reconcile(out):
    # This branch has only two possible donors, one receiver, and no pre-existing slack.
    a,b,c=map(F,out["got"])
    base=F(2,3)
    ta,tc=(sum((v for _,v,_ in out["realloc_"+n]), F(0)) for n in "AC")
    l,m=F(out["loss_L"]),F(out["loss_M"])
    idle=2-F(out["extraction"]["root"])
    checks={
        "nonnegative shares": min(l,m,ta,tc)>=0,
        "A cut": base-a==ta+l,
        "C cut": base-c==tc+m,
        "B gain used once": ta+tc==b-base,
        "loss totals": l+m==idle,
        "physical balance": a+b+c+idle==2,
    }
    for name,ok in checks.items():
        if not ok:
            print("nested mismatch",name)
    return sum(not ok for ok in checks.values())

def live():
    import nested
    from probe_option_a import run
    failures=check(run(*key) for key in settings())
    for key in itertools.product([False,True], repeat=3):
        out=nested.run(*key)
        print("child,mid,root",key,out)
        if out['problems']:
            failures+=1
        if key[:2]!=(True,True):
            continue
        # Proposed local transfer interpretation, conditional on maintaining the awards.
        # M authorization must also be checked in the engine before any debit.
        expected=dict(got=('1/2','5/6','1/2' if key[2] else '2/3'),
                      applied=('A','mid','root') if key[2] else ('A','mid'),
                      extraction={'mid':'4/3','root':'11/6' if key[2] else '2'},
                      kept_back_A='0',loss_L='0',realloc_A=(('a',F(1,6),('mid-moves',)),))
        for k,v in expected.items():
            if out[k]!=v:
                failures+=1
                print("nested mismatch",k,"expected",v,"got",out[k])
        failures += reconcile(out)
    return failures

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--csv',type=Path)
    group.add_argument('--generate',type=Path)
    group.add_argument('--live',action='store_true')
    args=p.parse_args()
    if args.generate:
        write(args.generate,[predict(*k) for k in settings()])
    elif args.csv:
        with args.csv.open(newline='',encoding='utf-8-sig') as fh:
            raise SystemExit(int(bool(check(csv.DictReader(fh)))))
    else:
        raise SystemExit(int(bool(live())))
