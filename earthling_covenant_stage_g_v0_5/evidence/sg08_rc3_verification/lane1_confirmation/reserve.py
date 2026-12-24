"""Set PYTHONPATH to the extracted Stage G root. Optional --legacy for v0.4."""
import tempfile
from fractions import Fraction as F
from pathlib import Path
from stage_b.models import EntityRoundInput
from stage_e.ecology import EcosystemState
from stage_f.coupling import HolonTree
from stage_f.holon import Commons, Holon, NodeRoundInput
from stage_f.supply import CommonsPolicy, SupplyRule
from stage_g.host import StageGHost
from tests.stage_g_test_helpers import host_recognize
import sys

def run(rule, alpha, reserve=4, demand=2, stock=60, shock=False):
    def mk():
        eco = EcosystemState(F(stock), F(reserve), F(120), F(20), F(16))
        pol = CommonsPolicy(F(60), F(15,2), F(1), F(1,4), True, rule)
        return HolonTree(Holon("root", (Holon("c1"), Holon("c2")), Commons(eco, pol)))
    with tempfile.TemporaryDirectory() as td:
        op = lambda: StageGHost.open(mk, Path(td)/"db",Path(td)/"cp",("J1","J2","J3"))
        inp={"c1": NodeRoundInput((EntityRoundInput("a1","a1",F(demand),F(0)),))}
        h=op()
        host_recognize(h,inp)
        if alpha is not None:
            h.set_regrowth_envelope("root", alpha, "ev")
        if shock:
            inp["root"]=NodeRoundInput((), shock=F(-70))
        r=h.run_round(1,inp,transaction_id="r1")
        step=r.nodes["root"].flow.step
        h.close()
        h=op()
        assert h.verify_host()==[]
        assert h.run_round(1,inp,transaction_id="r1")==r
        if shock:
            inp.pop("root")
            r2=h.run_round(2,inp,transaction_id="r2")
            paid2=r2.nodes["c1"].awards["a1"].preservation
            h.close()
            h=op()
            assert h.verify_host()==[]
            assert h.run_round(2,inp,transaction_id="r2")==r2
        h.close()
        row=(r.nodes["c1"].awards["a1"].preservation,step.extraction,step.reserve_draw,step.closing_stock,step.closing_reserve)
        if shock: row+=(paid2,)
        print(rule.value,alpha,reserve,*(str(v) for v in row),flush=True)
        return row
if __name__=="__main__":
    print("rule alpha opening_reserve paid extraction draw stock_close reserve_close")
    failures=[]
    for rule in (SupplyRule.STAGE_F, SupplyRule.RESERVE_LAST):
        for res in (0,1,4):
            base=run(rule,None,res)
            if "--legacy" in sys.argv: continue
            identity=run(rule,F(1),res)
            safe=run(rule,F(2,5),res)
            unsafe=run(rule,F(0),res)
            assert unsafe[1]==0
            if identity!=base or safe!=base:
                failures.append((rule.value,res))
    print("Round 1 shock -70, last column is round 2 paid")
    for rule in (SupplyRule.STAGE_F, SupplyRule.RESERVE_LAST):
        base=run(rule,None,2,shock=True)
        if "--legacy" in sys.argv: continue
        for alpha in (F(1),F(2,5)):
            if run(rule,alpha,2,shock=True)!=base:
                failures.append((rule.value,2,"shock",str(alpha)))
    print("changed despite sufficient regrowth",failures)
    assert not failures,failures
