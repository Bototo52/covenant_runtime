"""B11 exact thresholds with sufficient reserve and no ordinary allowance."""
from collections import Counter
from fractions import Fraction as F
from itertools import product
from stage_g.ecology import RegrowthEnvelope, plan_supply_under_envelope, compute_rule_a_telemetry
from stage_e.ecology import EcosystemState
from stage_f.supply import CommonsPolicy, SupplyRule, Source, piecewise_logistic_growth
eps=F(1,10**12)
c=Counter()
for s,d,m,partial in product(map(F,[21,22,25,30,35,40,45,50,55,60]),[F(1,3),F(1),F(2),F(5,2),F(4),F(6)],(0,-eps,eps),(True,False)):
    if s-d<20: continue
    growth=piecewise_logistic_growth(s-d,F(120))
    if growth<d: continue
    p=CommonsPolicy(F(60),d+m,F(1),F(1,4),partial,SupplyRule.RESERVE_LAST)
    e=EcosystemState(s,F(10),F(120),F(20),F(16))
    for offset,block in product((-eps,0,eps),(False,True)):
        a=d/growth+offset
        if not 0<=a<=1: continue
        env=RegrowthEnvelope("phys:root","root",1,alpha=str(a),configured=True)
        plan=plan_supply_under_envelope(e,p,d,env,has_unresolved_breach=block)
        tel=compute_rule_a_telemetry(e,p,d,env,has_unresolved_breach=block)
        assert plan.ordinary==0
        live=not block and m>=0 and offset>=0
        expected=(Source.FULL_EXCEPTION,d,0,False) if live else (Source.RESERVE,0,d,True)
        assert (plan.source,plan.exception,plan.reserve_draw,plan.reserve_before_exception)==expected,(s,d,a,m,block,plan)
        assert tel==(False,None,None)
        c["quarantine" if block else "live" if live else "reserve"]+=1
print("PASS",sum(c.values()),dict(c))
