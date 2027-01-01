"""All safeguards together, with the fixed detector: what is caught, and by what?"""
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from covenant_commons_v2_8_draft import SimConfig,run_simulation,detection_rates
from evaluate import EXT,scen
def job(a):
    n,N,harm,s=a;k=N/50;kw=scen(k)[n]
    c=SimConfig(n_agents=N,seed=s,enable_priority_access=True,enable_concentration_limit=True,enable_corr_diagnostic=True,corr_scale_with_n=True,enable_harm_audit=harm>0,harm_mult=harm or 2.0,**{**{a:b*k for a,b in EXT.items()},**kw})
    t,f=detection_rates(run_simulation(c),slice(80,400));return n,N,harm,100*t,100*f
if __name__=="__main__":
    S=["no cartel","phase-lag 10%","phase-lag, 5 agents","jitter 10%","split 50%"]
    J=[(n,N,h,100+s) for N,q in((50,10),(2000,2)) for n in S for h in(0,2.0,1.25) for s in range(q)]
    with ProcessPoolExecutor(2) as e:R=list(e.map(job,J))
    print("scenario, N | concentration+correlation caught/false | plus harm audit at 2.0 | plus harm audit at 1.25")
    for n in S:
        for N in(50,2000):
            m=[np.mean([r[3:] for r in R if r[:3]==(n,N,h)],0) for h in(0,2.0,1.25)]
            print(f"{n:22s}{N:6d} | {m[0][0]:6.1f} {m[0][1]:6.1f} | {m[1][0]:6.1f} {m[1][1]:6.1f} | {m[2][0]:6.1f} {m[2][1]:6.1f}")
