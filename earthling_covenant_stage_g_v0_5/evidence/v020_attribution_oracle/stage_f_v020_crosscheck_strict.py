"""Supplement to stage_f_v020_crosscheck.py. Python 3.12+, standard library.

python3 -I stage_f_v020_crosscheck_strict.py Stage_F_v020_Attribution_Oracle
Use --grid candidate.csv --nested candidate.txt for a matching fixture replay.
Exit 0 = accounting checks passed, 1 = discrepancy, 2 = missing/invalid input.
The original historical v0.19 grid and v0.18 nested log should exit 1.
Tests only these fixtures. A balanced journal cannot establish authorization.
"""
import argparse
import ast
import csv
from fractions import Fraction as F
from itertools import product
from pathlib import Path

BASE, SUPPLY = F(3,4), F(3,2)
FIELDS = "holder receiver extraction kept_back exception_cost loss realloc".split()
SETTINGS = {(F(i,8), F(j,8), F(k,8)) for i,j,k in product(range(2,6),range(9),range(6,9)) if j+k<=12}
COMBOS = set(product((False,True), repeat=3))

def read_csv(path):
    out = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            key = tuple(F(row[k]) for k in ("hold","h","r"))
            if key in out or key not in SETTINGS:
                raise ValueError(f"{path.name}: duplicate or unexpected setting {key}")
            out[key] = row
    if set(out)!=SETTINGS:
        raise ValueError(f"{path.name}: expected 72 unique settings, got {len(out)}")
    return out

def standalone(h,r):
    return min(F(1), r+(SUPPLY-h-r)*(2-r)/(4-h-r))-BASE

def check_grid(expected, actual):
    high = low = no_gain = solo = raw_bad = bad = 0
    for key, row in actual.items():
        a,b,e,k,c,l,t = (F(row[f]) for f in FIELDS)
        gain, idle, cut = b-BASE, SUPPLY-e, BASE-a
        physical = (0<=a<=key[0] and BASE<=b<=1 and idle>=0 and a+b==e
                    and cut==gain+idle and k==c==l==idle)
        raw_bad += not physical
        matches = all(F(row[f])==F(expected[key][f]) for f in FIELDS[:-1])
        valid = (physical and matches and F(expected[key]['realloc'])==gain==t
                 and row["applied"]=="A+root" and int(row["problems"])==0)
        high += t>gain
        low += t<gain
        no_gain += t>0 and gain==0
        solo += t==standalone(*key[1:])
        bad += not valid
    print(f"Grid {bad}/72 failed, physical mismatches {raw_bad}, transfer high {high}, "
          f"low {low}, positive with zero gain {no_gain}, matches parent alone {solo}/72")
    return bad

def read_log(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("child,mid,root "):
            continue
        key, data = line.removeprefix("child,mid,root ").split(") ", 1)
        combo = ast.literal_eval(key+")")
        if (combo not in COMBOS or combo in out or any(type(x) is not bool for x in combo)):
            raise ValueError(f"duplicate or unexpected combination {combo}")
        out[combo] = ast.literal_eval(data.replace("Fraction(", "("))
    if set(out)!=COMBOS:
        raise ValueError(f"{path.name}: need all eight nested combinations")
    return out

def transfers(row, node):
    total = F(0)
    for claimant, amount, orders in row["realloc_"+node]:
        v = F(*amount) if isinstance(amount,tuple) else F(amount)
        if claimant!=node.lower() or v<=0 or not orders:
            raise ValueError(f"invalid {node} transfer")
        total += v
    return total

def nested_errors(row, key):
    base = F(2,3)
    a,b,c = map(F,row["got"])
    mid,root = (F(row["extraction"][n]) for n in ("mid","root"))
    ta,tc = transfers(row,"A"),transfers(row,"C")
    l,m = F(row["loss_L"]),F(row["loss_M"])
    da,db,dc = base-a,b-base,base-c
    checks = {
        "fixture bounds": 0<=a<=base and base<=b<=1 and 0<=c<=base and min(l,m)>=0,
        "unchanged automatic baseline": any(key) or (a,b,c)==(base,)*3,
        "edge balances": mid==a+b and root==mid+c,
        "A cut": da==ta+l,
        "C cut": dc==tc+m,
        "recipient B": db==ta+tc,
        "loss totals": 2-root==l+m,
        "exception fields": F(row["kept_back_A"])==l and F(row["root_cost"])==m,
        "applied loss sources": (not l or (key[0] and "A" in row["applied"]))
                             and (not m or (key[2] and "root" in row["applied"])),
        "engine audit": not row["problems"],
    }
    # Additional proposed convention, separate from arithmetic. Applied only
    # when A and mid are both effective and the local transfer is demonstrated.
    if key[:2]==(True,True):
        checks["overlap regression exercised"] = (set(row['applied'])==(
            {"A","mid","root"} if key[2] else {"A","mid"}) and
            (a,b,c)==(F(1,2),F(5,6),F(1,2) if key[2] else base))
        checks["local attribution policy"] = ta==F(1,6) and l==0 and tc==0
    return [name for name,ok in checks.items() if not ok]

def check_log(runs):
    bad = 0
    for key,row in sorted(runs.items()):
        errors = nested_errors(row,key)
        a,b,c = map(F,row["got"])
        edge = F(row["extraction"]["mid"])-F(4,3)
        sign = "+" if edge>=0 else ""
        print(f"{key}: mid change {sign}{edge}, B gain {b-F(2,3)}, "
              f"recorded transfers {transfers(row,'A')+transfers(row,'C')}, "
              + (", ".join(errors) if errors else "OK"))
        bad += bool(errors)
    print(f"Nested {bad}/8 failed")
    return bad

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("kit",type=Path)
    p.add_argument("--grid",type=Path)
    p.add_argument("--nested",type=Path)
    args=p.parse_args()
    try:
        bad=check_grid(read_csv(args.kit/"expected.csv"),read_csv(args.grid or args.kit/"option_a_v019.csv"))
        bad+=check_log(read_log(args.nested or args.kit/"live_v018.txt"))
    except (OSError,KeyError,TypeError,ValueError,ZeroDivisionError,SyntaxError,csv.Error) as exc:
        p.error(str(exc))
    return int(bool(bad))

if __name__=="__main__":
    raise SystemExit(main())
