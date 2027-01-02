"""Group alert, and ten-seed versions of the 2,000-agent results. Takes about 30 minutes on two cores.

Parts: 1 cartel size, 2 made-up bids, 3 false flags by population, 4 automatic fine versus audit-only.
"""
from concurrent.futures import ProcessPoolExecutor
import sys
import numpy as np
from covenant_commons_v2_8_draft import run_simulation,detect_correlated_cluster as detect
from audit_checks import cfg,economy
from evaluate import job
LEVELS=(.10,.15,.20,.25,.30,.40)
CASES=[("none",0),("shock",0),("start",0),("sync",10),("sync",30),("sync",45),("sync",48),("sync",50),("sync",52),("sync",55),("sync",70),("sync",90),("split",50)]

def size(a):
    """Both views from one run. Seeds 400+ were not used earlier."""
    mode,pct,N,s=a;n=round(N*pct/100)
    kw=dict(cartel_mode="bid_spike",evasion_mode=mode,n_cartel=n) if n else {}
    if mode=="split":kw.update(evasion_mode="phase_lag",cartel_wealth_mult=4.,cartel_income_mult=3.6)
    o=run_simulation(cfg(N,400+s,corr_group_alert=True,**kw),compound_steps=[100,102,104,106] if mode=="shock" else None)
    p=slice(60,130) if mode=="shock" else slice(10,60) if mode=="start" else slice(60,400)
    c,r=o["is_cartel"],o["is_regular"];raw,med,ref=(o[k][p].astype(bool) for k in("corr_raw","corr_median","audit_referral"))
    d=(raw!=med).mean(1);x=lambda m,w:100*m[:,w].mean() if w.any() else np.nan
    return a[:3],[x(raw,c),x(raw,r),x(med,c),x(med,r),100*o["group_alert"][p].mean(),x(ref,c),x(ref,r),100*o["raw_only"][p].mean()/N,100*o["med_only"][p].mean()/N,100*d.max()]+[100*(d>=l).mean() for l in LEVELS]

def made_up(a):
    """Bids drawn directly. 'part': only a share of honest agents react. 'cartel': a 10% cartel during a shared reaction."""
    kind,x,N=a;rng=np.random.default_rng(8);out=[]
    for _ in range(200 if N<1000 else 20):
        f=rng.normal(size=(10,1));e=rng.normal(size=(10,N));who=np.zeros(N,bool)
        if kind=="equal":w=np.sqrt(x)*f+np.sqrt(1-x)*e
        if kind=="unequal":w=np.sqrt(x)*f*rng.uniform(.3,1.7,N)+np.sqrt(1-x)*e
        if kind=="part":who[:round(N*x)]=True;w=np.where(who,f+.1*e,.2*e)
        if kind=="steady":who[:N//10]=True;w=e*np.where(who,.05,1.)
        if kind=="cartel":who[:N//10]=True;w=np.where(who,3*rng.normal(size=(10,1))+.05*e,np.sqrt(x)*f+np.sqrt(1-x)*e)
        r,m=(detect(w,10,10,.85,50,k) for k in(False,True));d=(r!=m).mean();al=d>=.25
        out.append([al,(r&~m).mean(),(m&~r).mean(),r[who].mean() if who.any() else np.nan,(r&(not al))[who].mean() if who.any() else np.nan,(r&(not al))[~who].mean() if (~who).any() else np.nan])
    return 100*np.mean(out,0)

def group(R):
    K=list(dict.fromkeys(r[0] for r in R));return{k:np.array([r[1] for r in R if r[0]==k],float) for k in K}

if __name__=="__main__":
    part=sys.argv[1]
    with ProcessPoolExecutor(2) as ex:
        if part=="1":
            T=group(list(ex.map(size,[(m,p,N,s) for N in(50,2000) for m,p in CASES for s in range(10)])))
            print("1. Ten seeds. Cartel / honest matched, raw | same, median | steps with alert | cartel / honest referred by name | raw_only, med_only (% of agents) | largest disagreement")
            for(m,p,N),v in T.items():
                a=v.mean(0);print(f"   {m:5s}{p:3d}% {N:5d} | {a[0]:5.1f} {a[1]:5.1f} | {a[2]:5.1f} {a[3]:5.1f} | {a[4]:5.1f} | {a[5]:5.1f} {a[6]:5.1f} | {a[7]:5.1f} {a[8]:5.1f} | {v[:,9].max():5.1f}")
            print("   Range across seeds at 2,000 agents, 45% to 55%: honest matched raw; honest matched median; cartel matched median")
            for p in(45,50,55):
                v=T[("sync",p,2000)];print(f"   {p}% | "+" | ".join(f"{v[:,i].min():.1f} to {v[:,i].max():.1f}" for i in(1,3,2)))
            print("   Steps with alert if the trigger level were "+", ".join(f"{100*l:.0f}%" for l in LEVELS))
            for(m,p,N),v in T.items():print(f"   {m:5s}{p:3d}% {N:5d} | "+" ".join(f"{x:5.1f}" for x in v.mean(0)[10:]))
        if part=="2":
            print("2. Made-up bids: alert % | raw_only | med_only | marked group matched raw | marked group referred by name | others referred by name")
            J=[(k,x,N) for N in(50,2000) for k,x in(("equal",0),("equal",.1),("equal",.3),("equal",.5),("unequal",.5),("unequal",.7),("part",.2),("part",.3),("part",.45),("part",.55),("part",.9),("steady",0),("cartel",0),("cartel",.3),("cartel",.5))]
            for j,v in zip(J,ex.map(made_up,J)):print(f"   {j[0]:8s}{j[1]:.2f} {j[2]:5d} | "+" | ".join(f"{x:5.1f}" for x in v))
        if part=="3":
            T=group([((r[1],r[2]),[r[4]]) for r in ex.map(job,[("no cartel",N,f,100+s) for N in(50,200,800,2000) for f in(False,True) for s in range(10)])])
            print("3. No cartel, honest agents flagged, ten seeds: mean (95% interval)")
            for(N,f),v in T.items():
                h=2.262*v.std(ddof=1)/10**.5;print(f"   {N:5d} {'new' if f else 'old'} {v.mean():6.2f}% ({v.mean()-h:.2f} to {v.mean()+h:.2f})")
        if part=="4":
            T=group([(r[0],r[1:]) for r in ex.map(economy,[(m,N,d,s) for N in(50,2000) for m in("no cartel","synchronized 10%","phase-lagged 10%","split 50%") for d in(False,True) for s in range(10)])])
            print("4. All safeguards on, ten seeds: honest penalized % | cartel penalized % | mean fine per honest agent per step | cartel share of reserves % | honest below floor %")
            for(m,N,d),v in T.items():print(f"   {m:17s}{N:5d} {'audit-only' if d else 'auto-fine ':10s} | "+" | ".join(f"{x:6.2f}" for x in v.mean(0)))
