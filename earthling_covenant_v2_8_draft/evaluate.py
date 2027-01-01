"""Old versus population-aware detector. Resources grow with population. Seeds 100+ were not used earlier."""
import sys,json
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from covenant_commons_v2_8_draft import SimConfig,run_simulation,detection_rates
EXT=dict(K=1000.,S_init=800.,F_max=65.,exo_restoration_rate=12.,R_ref=100.,voucher_fund_cap=500.,buffer_init=1500.,buffer_cap=2000.)
SP=dict(cartel_mode="bid_spike")
def scen(k): return {
 "no cartel":{}, "no cartel, shocks":{"_sh":1}, "no cartel, low income":dict(income_per_step=2.),
 "sync 10%":dict(SP,evasion_mode="sync",n_cartel=int(5*k)),
 "phase-lag 10%":dict(SP,evasion_mode="phase_lag",n_cartel=int(5*k)),
 "phase-lag, 5 agents":dict(SP,evasion_mode="phase_lag",n_cartel=5),
 "sync, 2 agents":dict(SP,evasion_mode="sync",n_cartel=2),
 "jitter 10%":dict(SP,evasion_mode="noisy_jitter",n_cartel=int(5*k)),
 "split 50%":dict(SP,evasion_mode="phase_lag",n_cartel=int(25*k),cartel_wealth_mult=4.,cartel_income_mult=3.6)}
def job(a):
    name,N,fix,s=a;k=N/50;kw=scen(k)[name];sh=kw.pop("_sh",0)
    # correlation detector alone, so the concentration limit cannot hide a miss
    c=SimConfig(n_agents=N,seed=s,enable_priority_access=True,enable_corr_diagnostic=True,corr_scale_with_n=fix,**{**{a:b*k for a,b in EXT.items()},**kw})
    o=run_simulation(c,compound_steps=[100,102,104,106] if sh else None);p=slice(60,400)
    tp,fp=detection_rates(o,p);return name,N,fix,tp*100,fp*100
if __name__=="__main__":
    J=[(n,N,f,100+s) for N,S in((50,10),(200,10),(800,5),(2000,2)) for n in scen(1) for f in(False,True) for s in range(S)]
    with ProcessPoolExecutor(2) as ex: R=list(ex.map(job,J))
    print(f"{'scenario':24s}{'N':>6s} | old caught/false | new caught/false")
    for n in scen(1):
        for N in(50,200,800,2000):
            m=[np.mean([r[3:] for r in R if r[:3]==(n,N,f)],0) for f in(False,True)]
            print(f"{n:24s}{N:6d} | {m[0][0]:6.1f} {m[0][1]:6.1f}    | {m[1][0]:6.1f} {m[1][1]:6.1f}")
