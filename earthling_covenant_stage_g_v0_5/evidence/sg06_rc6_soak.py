"""Randomized SG06 histories. Restarts the host after every step and checks invariants.
    PYTHONDONTWRITEBYTECODE=1 python3 -B sg06_rc6_soak.py . FIRST_SEED COUNT"""
import sys,random,tempfile,shutil,collections
from pathlib import Path
from fractions import Fraction as F
from dataclasses import replace
sys.path.insert(0,sys.argv[1])
from stage_b.verification import PanelVote
from stage_b.models import NeedClass
from stage_f.coupling import HolonTree
from stage_f.holon import *
from stage_g.host import StageGHost
from stage_g.topology import *
from stage_g.topology import compute_projected_settlement,_authority_effective_preservation
from stage_g.codec import ReferralStatus,snapshot_tree,dumps
from tests.stage_f_fixtures import commons,person,recognize,evidence,REVIEWERS,REVIEW_VOTES
from tests.test_stage_g_sg06 import _build_disjoint_approvals as appr
def carried(T,W=()):
    """Everything a handoff must not change: all state except the fresh ledger chains and set-aside withdrawals."""
    q=snapshot_tree(T);q.pop("topology_version");q["state"]=replace(q["state"],records={});q["withdrawals"]={k:v for k,v in q["withdrawals"].items() if k not in W}
    return dumps(q)
pv=lambda *n:tuple(PanelVote(i,True) for i in n)
IDS=["A","B","C","D","E","G"]
def run(seed,st):
    R=random.Random(seed);par={"root":None}
    for i in IDS: par[i]=R.choice(list(par))
    com={i:(R.choice([2,3,5,9]) if R.random()<.7 else None) for i in IDS};com["root"]=R.choice([6,9,14,30])
    def mk():
        def b(n): return Holon(n,tuple(b(c) for c in par if par[c]==n),None if com[n] is None else commons(100,flow=com[n]))
        return HolonTree(b("root"))
    x={n:NodeRoundInput(tuple(person(f"{n.lower()}{k}",R.choice([1,2]),R.choice([0,1]),0) for k in range(R.randint(0,2)))) for n in par}
    d=Path(tempfile.mkdtemp());ros=tuple(f"P{i}" for i in range(1,17))
    op=lambda:StageGHost.open(mk,d/"a.db",d/"c.json",ros,("EXT","EXT2"))
    h=op();recognize(h.tree,x);h.persist_recognition();rn=1;h.run_round(1,x);tx=0
    def restart(h):
        a=compute_state_digest(h.tree);assert h.verify_host()==[],h.verify_host();h.close();h=op();assert compute_state_digest(h.tree)==a,"state changed over restart";assert h.verify_host()==[];st["restarts"]+=1;return h
    for step in range(9):
        k=R.choice(["round","move","move","order","review","ack","roster","barelog"])
        T=h.tree
        if k=="round": rn+=1;h.run_round(rn,x)
        elif k=="order":
            c=[c for s in T.state.nodes.values() for c in s.open_cases if c.kind in SHORTAGES]
            if c:
                c=R.choice(c);al={(n,e.entity_id):F(R.randint(0,2),2) for n in T.topology.subtree[c.node_id] for e in x[n].entities};f=rn+R.choice([1,1,2])
                p=R.sample(ros,2);
                try:h.issue_panel_order(f"o{step}",c.case_id,al,"w",pv(*p),set(p),f,f+R.randint(0,3));st["orders"]+=1
                except (ValueError,PermissionError):pass
        elif k=="review":
            q=T.review_queue()
            if q:
                p=R.sample(ros,2)
                try:h.complete_review(R.choice(q)[0].case_id,"ok",pv(*p),set(p));st["reviews"]+=1
                except (ValueError,PermissionError):pass
        elif k=="ack":
            for r in h.store.load_referrals():
                if r.status is ReferralStatus.DISPATCHED:
                    try:h.acknowledge_referral(r.referral_id,r.recipient_id,r.referral_digest);st["acks"]+=1
                    except Exception as e:st["ack:"+type(e).__name__]+=1
                    break
        elif k=="barelog":
            c=[n for n in T.topology.nodes.values() if n.commons is not None and n.authority is None]
            if c:
                c=R.choice(c).node_id;was={(n,e):w.recognized for n,q in T.state.report.nodes.items() for e,w in q.awards.items()};dg=compute_state_digest(T)
                try:h.ensure_authority(c);st["bare log ok"]+=1
                except ValueError:st["bare log refused"]+=1;assert compute_state_digest(h.tree)==dg and h.tree.topology.nodes[c].authority is None,"refusal left traces"
                rn+=1;r=h.run_round(rn,x)
                for n,q in r.nodes.items():
                    for e,w in q.awards.items(): assert w.recognized>=was[(n,e)],"bare log cut someone"
        elif k=="roster": h.update_roster(("P1",));h.update_roster(ros)
        else:
            t=T.topology;pm=parent_map_from_tree(T);m=R.choice(IDS);np=[n for n in pm if n not in t.subtree[m] and n!=pm[m]]
            if np:
                np=R.choice(np);old=pm[m];oa=set(t.ancestors[old]);joined=[a for a in t.ancestors[np] if a not in oa]
                for a in joined:
                    if t.nodes[a].commons is None: continue
                    inside=t.subtree[a]|t.subtree[m];have=t.nodes[a].authority;seen=set();specs=[]
                    for z in t.nodes.values():
                        if z.authority is None or z.node_id==a: continue
                        for dc in list(z.authority.log):
                            key=(dc.claimant,dc.need_class,dc.obligation_id)
                            if dc.claimant[0] in inside and key not in seen and (have is None or have.latest_for(*key) is None):
                                seen.add(key);specs.append((dc.claimant,dc.need_class,dc.obligation_id,dc.amount,evidence(dc.amount,floor=dc.floor),REVIEWERS,REVIEW_VOTES,rn+1,dc.assignment_id,dc.commitment_id,dc.floor,10**6))
                    if have is None: h.ensure_authority(a,initial_reviews=specs);st["first logs"]+=1
                    else:
                        for sp in specs: h.review_recognition(a,*sp)
                det=detect_affected_orders(h.tree,m,old,np);by={o.order_id:o for o in h.tree.orders}
                ok=None
                for mode in("still_applies","set_aside_for_independent_review"):
                    ds=tuple(AffectedOrderDisposition(o,by[o].node_id,"r",mode) for o in det);sa=[(o,"x") for o in det] if mode.startswith("set") else []
                    pr,_=compute_projected_settlement(h.tree,m,np,x,sa);p=TopologyHandoffPlan(m,old,np,pr,affected_orders=ds)
                    try:
                        pre=carried(h.tree);refs={r.referral_id:r.referral_digest for r in h.store.load_referrals()};h.apply_topology_handoff(p,appr(h,p),f"t{tx}",dry_run_inputs=x);ok=mode
                        assert carried(h.tree,{o for o,_ in sa})==pre,"handoff changed carried state"
                        now={r.referral_id:r.referral_digest for r in h.store.load_referrals()};assert all(now.get(i)==g for i,g in refs.items()),"referral changed";break
                    except TopologyHandoffError as e:err=str(e)
                tx+=1
                if ok is None: st["refused: "+err[:60]]+=1
                else:
                    st["moves"]+=1;st["moves with orders"]+=bool(det);h=restart(h);before={(n,e):w.recognized for n,q in h.tree.state.report.nodes.items() for e,w in q.awards.items()}
                    rn+=1;r=h.run_round(rn,x)
                    for n,q in r.nodes.items():
                        for e,w in q.awards.items(): assert w.recognized>=before[(n,e)],f"recognized preservation fell for {n}/{e}: {before[(n,e)]}->{w.recognized}"
                    got={n:{e:str(w.preservation) for e,w in q.awards.items()} for n,q in r.nodes.items()}
                    for n,c in pr.items():
                        if c!="unchanged":
                            for e,v in c.items(): assert got[n][e]==v.split("->")[1],"projection wrong"
                    st["projections checked"]+=1
        h=restart(h)
    h.close();shutil.rmtree(d)
if __name__=="__main__":
    st=collections.Counter();bad=0;a,n=int(sys.argv[2]),int(sys.argv[3])
    for s in range(a,a+n):
        try:run(s,st)
        except Exception as e:
            bad+=1
            if bad<=6: print("seed",s,type(e).__name__,str(e)[:300])
    print(n,"histories,",bad,"failed");print(dict(st))
