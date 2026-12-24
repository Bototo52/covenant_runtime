"""Differential over supported policies, plus P2 checks against the selected plan."""
from itertools import product
from fractions import Fraction as F
from collections import Counter
from stage_f.supply import SupplyRule, Source, CommonsPolicy, plan_supply, piecewise_logistic_growth
from stage_e.ecology import EcosystemState
from stage_g.ecology import RegrowthEnvelope, plan_supply_under_envelope, compute_rule_a_telemetry

counts=Counter()
bad=Counter()
for rule,s,r,d,partial in product(SupplyRule,(20,21,22,25,30,45,55,60,62,65,70,90,100,120),(0,1,4,16),(0,1,2,4,F(15,2),8,12),(False,True)):
    eco=EcosystemState(F(s),F(r),F(120),F(20),F(16))
    pol=CommonsPolicy(F(60),F(15,2),F(1),F(1,4),partial,rule,F(3) if rule is SupplyRule.FIXED_CAP else None)
    frozen=plan_supply(eco,pol,F(d))
    for a,bar in ((None,False),(F(1),False),(F(2,5),False),(F(0),False),(F(1),True)):
        env=RegrowthEnvelope("phys:root","root",1,alpha=str(a),configured=True) if a is not None else None
        plan=plan_supply_under_envelope(eco,pol,F(d),env,has_unresolved_breach=bar)
        tel=compute_rule_a_telemetry(eco,pol,F(d),env,has_unresolved_breach=bar)
        if not bar and a in (None,F(1)):
            key=(rule.value,"implicit" if a is None else "explicit 1")
            counts[key]+=1
            bad[key]+=int(plan!=frozen)
        if bar:
            assert not plan.exception
        expected=(False,None,None)
        if (not bar and partial and rule in (SupplyRule.STAGE_F,SupplyRule.RESERVE_LAST)
            and plan.source in (Source.PARTIAL_EXCEPTION,Source.SHORT)):
            rise=pol.rise_share*min(F(d)-plan.reserve_draw,pol.max_flow)
            h=(plan.ordinary+plan.exception) if plan.source is Source.PARTIAL_EXCEPTION else F(0)
            g=piecewise_logistic_growth(F(s)-h,F(120))
            expected=(True,rise,(a if a is not None else F(1))*g-h-rise)
        counts["telemetry"]+=1
        bad["telemetry"]+=int(tel!=expected)
for k in counts:
    print(k,counts[k],"cases",bad[k],"differences")
assert not any(bad.values())
