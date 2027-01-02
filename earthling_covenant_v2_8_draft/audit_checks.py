"""Median subtraction and audit-only. Seeds 300+ were not used earlier. Takes about 10 minutes."""
from concurrent.futures import ProcessPoolExecutor
import sys
import numpy as np
from covenant_commons_v2_8_draft import SimConfig,run_simulation,detect_correlated_cluster as detect
from evaluate import EXT

def cfg(N,s,**kw):
    k=N/50
    return SimConfig(n_agents=N,seed=s,**{**dict(enable_priority_access=True,enable_corr_diagnostic=True,corr_scale_with_n=True,corr_audit_only=True),**{a:b*k for a,b in EXT.items()},**kw})

def share(a):
    """Referrals from the correlation check alone, by cartel size."""
    mode,pct,N,med,s=a;n=round(N*pct/100)
    kw=dict(cartel_mode="bid_spike",evasion_mode=mode,n_cartel=n) if n else {}
    if mode=="split":kw.update(evasion_mode="phase_lag",cartel_wealth_mult=4.,cartel_income_mult=3.6)
    o=run_simulation(cfg(N,300+s,corr_subtract_median=med,**kw),compound_steps=[100,102,104,106] if mode=="shock" else None)
    r=o["audit_referral"][60:130 if mode=="shock" else 400]
    return a[:4],100*r[:,o["is_cartel"]].mean() if n else np.nan,100*r[:,o["is_regular"]].mean()

def economy(a):
    """All safeguards on, harm audit at 1.25. Automatic fine versus audit-only with median subtraction."""
    name,N,audit,s=a;k=N/50
    kw={"no cartel":{},"synchronized 10%":dict(cartel_mode="bid_spike",evasion_mode="sync",n_cartel=int(5*k)),
        "phase-lagged 10%":dict(cartel_mode="bid_spike",evasion_mode="phase_lag",n_cartel=int(5*k)),
        "split 50%":dict(cartel_mode="bid_spike",evasion_mode="phase_lag",n_cartel=int(25*k),cartel_wealth_mult=4.,cartel_income_mult=3.6)}[name]
    o=run_simulation(cfg(N,300+s,enable_concentration_limit=True,enable_harm_audit=True,harm_mult=1.25,corr_audit_only=audit,corr_subtract_median=audit,**kw))
    p=slice(80,400);c,r=o["is_cartel"],o["is_regular"]
    return a[:3],100*o["flagged"][p][:,r].mean(),100*o["flagged"][p][:,c].mean() if c.any() else np.nan,o["surcharges"][p][:,r].mean(),100*o["cartel_share"][p].mean(),100*(o["reserves"][p][:,r]<10).mean()

def factor(a):
    """Made-up honest bids. 'mixed': a tenth of agents have a twentieth of the usual variation."""
    kind,rho,N=a;rng=np.random.default_rng(6);r=[]
    for _ in range(60 if N<1000 else 12):
        b=np.sqrt(rho)*(rng.uniform(.3,1.7,N) if kind=="unequal" else np.ones(N))
        sd=np.where(np.arange(N)<N//10,.05,1.) if kind=="mixed" else np.ones(N)
        w=(rng.normal(size=(10,1))*b+np.sqrt(1-rho)*rng.normal(size=(10,N)))*sd
        f=[detect(w,10,10,.85,50,m) for m in(False,True)]
        r.append([f[0].mean(),f[1].mean(),f[1][:N//10].mean()])
    return 100*np.mean(r,0)

def table(ex,fn,J,n):
    R=list(ex.map(fn,J));K=list(dict.fromkeys(r[0] for r in R))
    return {k:np.mean([r[1:] for r in R if r[0]==k],0) for k in K}

if __name__=="__main__":
    want=sys.argv[1:] or ["1","2","3"]
    with ProcessPoolExecutor(2) as ex:
        if "1" in want:
            C=[("none",0),("shock",0),("sync",10),("sync",30),("sync",45),("sync",50),("sync",55),("sync",70),("split",50)]
            J=[(m,p,N,d,s) for N,q in((50,10),(2000,1)) for m,p in C for d in(False,True) for s in range(q)]
            T=table(ex,share,J,0)
            print("1. Correlation check alone: % of cartel referred / % of honest agents referred\n   cartel      N     | raw bids        | median subtracted")
            for N in(50,2000):
                for m,p in C:
                    a,b=T[(m,p,N,False)],T[(m,p,N,True)];print(f"   {m:6s}{p:3d}% {N:5d} | {a[0]:6.1f} {a[1]:6.1f}   | {b[0]:6.1f} {b[1]:6.1f}",flush=True)
        if "2" in want:
            J=[(m,N,d,s) for N,q in((50,10),(2000,2)) for m in("no cartel","synchronized 10%","phase-lagged 10%","split 50%") for d in(False,True) for s in range(q)]
            T=table(ex,economy,J,0)
            print("2. All safeguards on: honest penalized % | cartel penalized % | mean fine per honest agent per step | cartel share of reserves % | honest below floor %")
            for(m,N,d),v in T.items():print(f"   {m:17s}{N:5d} {'audit-only' if d else 'auto-fine ':10s} | "+" | ".join(f"{x:6.2f}" for x in v),flush=True)
        if "3" in want:
            print("3. Made-up honest bids, % referred: raw | median subtracted | median subtracted, first tenth of agents")
            J=[(k,r,N) for N in(50,2000) for k,r in(("equal",0),("equal",.5),("equal",.7),("unequal",.3),("unequal",.5),("unequal",.7),("mixed",0))]
            for j,v in zip(J,ex.map(factor,J)):print(f"   {j[0]:8s} rho={j[1]:.1f} N={j[2]:5d} | "+" | ".join(f"{x:5.1f}" for x in v),flush=True)
