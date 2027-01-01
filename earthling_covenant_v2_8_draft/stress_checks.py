"""Three checks asked for in review. All use the draft's population-aware threshold.

1. False flags at 2,000 agents with 10 seeds.
2. A five-agent synchronized cartel whose bids carry increasing private noise.
3. Honest agents who react to the same thing: the model's own shocks, then an added common factor.
"""
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import covenant_commons_v2_8_draft as m
from covenant_commons_v2_8_draft import SimConfig,run_simulation,detection_rates,detect_correlated_cluster as detect
from evaluate import EXT

def cfg(N,s,**kw):
    k=N/50
    return SimConfig(n_agents=N,seed=s,enable_priority_access=True,enable_corr_diagnostic=True,corr_scale_with_n=True,**{**{a:b*k for a,b in EXT.items()},**kw})

def one(s):
    return 100*detection_rates(run_simulation(cfg(2000,200+s)),slice(60,400))[1]

def native(a):
    N,s,inc=a
    o=run_simulation(cfg(N,200+s,income_per_step=inc),compound_steps=[100,102,104,106],compound_severity=0.35)
    f=100*o["flagged"].mean(1)
    return N,inc,f[60:100].mean(),f[101:130].mean(),f[101:130].max()

def noisy(a):
    """Cartel bids as in the simulation's 'sync' mode, with private noise sd. Honest bids: independent 5% noise."""
    sd,n,ref=a;rng=np.random.default_rng(int(sd*1e4)+n);hit=[]
    for _ in range(60):
        st=m.init_state(SimConfig(seed=int(rng.integers(1e6)),cartel_mode="bid_spike",n_cartel=5));sig=st.shared_signals
        t=np.arange(60,70)+rng.integers(0,300)
        w=0.4*rng.normal(1,.05,(10,n));base=.85+.06*np.sin(t/3)+sig[t%len(sig)]
        w[:,:5]=np.clip(base[:,None]+rng.normal(0,sd,(10,5)),.70,.95)
        hit.append(detect(w,10,10,.85,ref)[:5].mean())
    return 100*np.mean(hit)

def factor(a):
    """Honest only. rho = average correlation between two honest agents' bids. Optionally subtract the step median."""
    rho,n,demean,hetero=a;rng=np.random.default_rng(5);r=[]
    for _ in range(40 if n<1000 else 12):
        b=np.sqrt(rho)*(rng.uniform(.3,1.7,n) if hetero else np.ones(n))
        w=rng.normal(size=(10,1))*b+np.sqrt(1-rho)*rng.normal(size=(10,n))
        if demean:w=w-np.median(w,axis=1,keepdims=True)
        r.append(detect(w,10,10,.85,50).mean())
    return 100*np.mean(r)

if __name__=="__main__":
    with ProcessPoolExecutor(2) as ex:
        v=np.array(list(ex.map(one,range(10))));se=v.std(ddof=1)/10**.5
        print(f"1. N=2000, 10 seeds: false flags {v.mean():.2f}% (95% CI {v.mean()-2.262*se:.2f} to {v.mean()+2.262*se:.2f})",flush=True)
        print("2. Five-agent cartel, private noise sd -> % caught: N=50 | N=2000 old 0.85 | N=2000 new")
        for sd in(.004,.01,.015,.02,.03,.05,.08):
            x=list(ex.map(noisy,[(sd,50,None),(sd,2000,None),(sd,2000,50)]));print(f"   {sd:.3f}: "+" | ".join(f"{i:5.1f}" for i in x),flush=True)
        print("3a. Model's own compound shocks, honest only: before | 29 steps after | worst step")
        R=list(ex.map(native,[(N,s,i) for N,q in((50,10),(2000,3)) for i in(10.,2.,.5) for s in range(q)]))
        for N in(50,2000):
            for i in(10.,2.,.5):
                print(f"   N={N} income={i}: "+" | ".join(f"{x:5.1f}%" for x in np.mean([r[2:] for r in R if r[:2]==(N,i)],0)),flush=True)
        print("3b. Added common factor: rho -> false flags at N=50 | N=2000 | N=2000 minus median (equal reactions) | minus median (unequal reactions)")
        for rho in(0,.1,.2,.3,.5,.7):
            x=list(ex.map(factor,[(rho,50,0,0),(rho,2000,0,0),(rho,2000,1,0),(rho,2000,1,1)]));print(f"   {rho:.1f}: "+" | ".join(f"{i:5.1f}%" for i in x),flush=True)
