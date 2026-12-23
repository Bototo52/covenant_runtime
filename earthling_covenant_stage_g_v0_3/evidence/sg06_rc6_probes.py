"""SG06 RC5 review probes. Run from the candidate folder:
    PYTHONDONTWRITEBYTECODE=1 python3 -B sg06_rc5_probes.py .
Prints what the candidate actually did. Uses temporary databases only."""
import sys,tempfile,sqlite3
from pathlib import Path
from fractions import Fraction as F
from dataclasses import replace
from types import MappingProxyType as M
sys.path.insert(0,sys.argv[1])
from stage_b.verification import PanelVote
from stage_b.models import NeedClass
from stage_f.coupling import HolonTree
from stage_f.holon import *
from stage_f.recognition import SharedAuthority
from stage_g.host import StageGHost
from stage_g.topology import *
from stage_g.topology import rebuild_tree_from_parent_map,compute_projected_settlement
from stage_g.storage import CrashInjected
from stage_g.codec import dumps,loads
from tests.stage_f_fixtures import commons,person,recognize,evidence,REVIEWERS,REVIEW_VOTES
from tests.test_stage_g_sg06 import _build_disjoint_approvals as appr
pv=lambda *n:tuple(PanelVote(i,True) for i in n)
def mk(fl,mid=False):
    def f():
        sib=Holon("sib",(),commons(100,flow=fl[1])); r=(Holon("child",(Holon("sub"),),commons(100,flow=fl[0])),sib)
        if mid: r=r+(Holon("group"),)
        return HolonTree(Holon("root",r,commons(100,flow=fl[2])))
    return f
x={"sub":NodeRoundInput((person("a",2,0,0),person("b",2,0,0))),"child":NodeRoundInput((person("c",2,0,0),)),"sib":NodeRoundInput((person("sx",2,0,0),)),"root":NodeRoundInput((person("r0",2,0,0),))}
class H:
    def __init__(s,fl=(6,6,20),roster=tuple(f"P{i}" for i in range(1,9)),mid=False,ext=("EXT",)):
        s.d=Path(tempfile.mkdtemp());s.fl=fl;s.roster=roster;s.mid=mid;s.ext=ext;s.open()
    def open(s): s.h=StageGHost.open(mk(s.fl,s.mid),s.d/"a.db",s.d/"c.json",s.roster,s.ext);return s.h
    def start(s,inp=x): s.inp=inp; recognize(s.h.tree,inp);s.h.persist_recognition();return s.h.run_round(1,inp)
    def rec(s,amount=None,dst="sib",at=None,classes=(NeedClass.PRESERVATION,),existing=True,sxamt=None):
        n=s.h.tree.topology.nodes[dst]
        if n.authority is None: object.__setattr__(n,"authority",SharedAuthority(dst))
        for _,hist in list(s.h.tree.topology.nodes["child"].authority._by_slot.items()):
            d=hist[0]
            if d.claimant[0]=="sub" and d.need_class in classes:
                m=amount or d.amount
                n.authority.review(d.claimant,d.need_class,d.obligation_id,m,evidence(m,floor=d.floor),REVIEWERS,REVIEW_VOTES,at or (s.h.tree.state.round_num or 0)+1,d.assignment_id,d.commitment_id,d.floor,valid_through=10**6)
        if existing:
            for d in [d for d in s.h.tree.topology.nodes["root"].authority.log if d.claimant[0]=="sib" and d.need_class in classes]:
                m=sxamt or d.amount
                n.authority.review(d.claimant,d.need_class,d.obligation_id,m,evidence(m,floor=d.floor),REVIEWERS,REVIEW_VOTES,(s.h.tree.state.round_num or 0)+1,d.assignment_id,d.commitment_id,d.floor,valid_through=10**6)
        s.h.persist_recognition("dst")
    def honest(s,p):
        sa=[(d.order_id,"x") for d in p.affected_orders if d.status.startswith("set_aside")]
        return replace(p,projected_settlement=compute_projected_settlement(s.h.tree,p.moved_holon_id,p.new_parent_id,s.inp,sa)[0])
    def move(s,p=None,a=None,tx="h",auto=False,**k):
        p=p or PL()
        if "dry_run_inputs" not in k: k["dry_run_inputs"]=s.inp; auto=auto or a is None
        if auto: p=s.honest(p)
        return s.h.apply_topology_handoff(p,a or appr(s.h,p),tx,**k)
def T(n,f):
    try: print(f"[{n}]",f())
    except Exception as e: print(f"[{n}] EXC",type(e).__name__,str(e)[:200])
PL=lambda **k:TopologyHandoffPlan("sub","child","sib",{"sub":"unchanged"},**k)
AO=lambda i,n,**k:AffectedOrderDisposition(i,n,"r",**k)
def paid(r,n="sub"): return {k:(str(w.preservation),str(w.operating)) for k,w in r.nodes[n].awards.items()}
def case(s,n="child",k=None): return next(c for c in s.h.tree.state.nodes[n].open_cases if (c.kind in SHORTAGES if k is None else c.kind is k)).case_id
print("--- RC1 findings, recognition supplied")
def a1(): s=H();s.start();s.rec();s.move();r=s.h.run_round(2,x);v=s.h.verify_host();s.h.close();s.open();return paid(r),v,s.h.verify_host()
T("clean move + reboot",a1)
def a2(who,votes):
    s=H();s.start();s.rec();a=appr(s.h,PL());a[0]=replace(a[0],voters=who,votes=votes);s.move(a=a);return "ACCEPTED"
T("off-roster names",lambda:a2(("ghost1","ghost2"),pv("ghost1","ghost2")))
def tam(sql):
    s=H();s.start();s.rec();s.move();s.h.run_round(2,x);s.h.close();c=sqlite3.connect(s.d/"a.db")
    for q in sql:c.execute(q)
    c.commit();c.close();s.open();return "TAMPERED, booted"
T("tamper child",lambda:tam(["delete from holon_records where epoch=1 and node_id='child'"]))
T("tamper root rec",lambda:tam(["update holon_records set record_json=replace(record_json,'root','r00t') where epoch=1 and node_id='root'"]))
T("tamper map",lambda:tam(["update epochs set topology_version='z' where epoch=1"]))
T("tamper old root hash",lambda:tam(["update round_commits set root_hash='z' where round_num=1"]))
def rep():
    s=H();s.start();s.rec();s.move();s.h.run_round(2,x);s.h.close();c=sqlite3.connect(s.d/"a.db");j=loads(c.execute("select report_json from round_commits where round_num=1").fetchone()[0])
    n=dict(j.nodes);aw=dict(n["sub"].awards);aw["a"]=replace(aw["a"],preservation=F(999));n["sub"]=replace(n["sub"],awards=M(aw));c.execute("update round_commits set report_json=? where round_num=1",(dumps(replace(j,nodes=M(n))),));c.commit();c.close();s.open();return "TAMPERED, booted; stored round 1 now says a got",s.h.store.get_round_commit(1).report.nodes["sub"].awards["a"].preservation
T("tamper amounts in old report",rep)
def stock(also):
    s=H();s.start();s.rec();s.move();s.h.close();c=sqlite3.connect(s.d/"a.db");sn=loads(c.execute("select value from meta where key='last_snapshot_json'").fetchone()[0]);st=sn["state"];n=dict(st.nodes);n["sib"]=replace(n["sib"],commons=replace(n["sib"].commons,stock=F(5)));sn["state"]=replace(st,nodes=M(n));c.execute("update meta set value=? where key='last_snapshot_json'",(dumps(sn),))
    if also:c.execute("update meta set value=? where key='last_state_digest'",(sn["state"].digest(),))
    c.commit();c.close();s.open();return "TAMPERED, booted, stock",s.h.tree.state.nodes["sib"].commons.stock
T("tamper stock after handoff",lambda:stock(0));T("tamper stock + its digest",lambda:stock(1))
def up():
    s=H();s.start();s.h.close();c=sqlite3.connect(s.d/"a.db")
    c.execute("create table l(node_id text not null,seq integer not null,round_num integer not null,entry_hash text not null,record_json text not null,primary key(node_id,seq))");c.execute("insert into l select node_id,seq,round_num,entry_hash,record_json from holon_records");c.execute("drop table holon_records");c.execute("alter table l rename to holon_records")
    for t in("epochs","handoffs","review_bars","outbox_path_maps","affected_orders"):c.execute("drop table "+t)
    c.execute("delete from meta where key in('current_epoch','epoch_base_round','last_state_digest')");c.commit();c.close();s.open();s.rec();s.move();return "retry ok round",s.h.run_round(1,x).round_num
T("v0.2 upgrade + epoch-1 retry",up)
for pt in("before_publish","mid_write","after_publish"):
    def cr():
        s=H();s.start();s.rec()
        def k(z):
            if z==pt: raise CrashInjected(z)
        try:s.move(crash_hook=k)
        except CrashInjected:pass
        s.h.close();s.open();e=s.h.store.current_epoch();r=s.h.run_round(2,x);return "epoch",e,s.h.verify_host(),paid(r)
    T("crash "+pt,cr)
def back(): s=H();s.start();s.rec();s.move();p=TopologyHandoffPlan("sub","sib","child",{"x":"y"});s.move(p,tx="h2");r=s.h.run_round(2,x);s.h.close();s.open();return "epoch",s.h.store.current_epoch(),s.h.verify_host(),paid(r)
T("back-to-back / away and back",back)
print("--- new: recognition")
def n1(): s=H();s.start();s.rec(amount=F(1,2));s.move();return "plan 'unchanged' accepted with 1/2 recognized; paid",paid(s.h.run_round(2,x))
T("smaller amount recognized",n1)
def n2(): s=H();s.start();s.rec(at=9);s.move();return "recognition starts round 9, accepted; round 2 paid",paid(s.h.run_round(2,x))
T("future-dated recognition",n2)
def n3():
    s=H();s.start();au=s.h.tree.topology.nodes["child"].authority;rt=s.h.tree.topology.nodes["root"].authority
    for m in(au,rt):
        d=next(d for d in m.log if d.claimant==("sub","a"));q=m.review(("child","c"),d.need_class,d.obligation_id,F(2),evidence(F(2)),REVIEWERS,REVIEW_VOTES,2)
    s.h.persist_recognition();still=au.effective(d.need_class,d.obligation_id,2).claimant;s.rec()
    # sib recognizes b only: rebuild its log without a
    n=s.h.tree.topology.nodes["sib"];n.authority.__init__("sib");d=next(d for d in au.log if d.claimant==("sub","b"));n.authority.review(d.claimant,d.need_class,d.obligation_id,d.amount,evidence(d.amount),REVIEWERS,REVIEW_VOTES,2);s.h.persist_recognition()
    s.move();return "rival claim",q.status.value,"; still recognized for",still,"; sib never recognized a, handoff ACCEPTED; paid",paid(s.h.run_round(2,x))
T("refused rival claim hides a real need",n3)
def n4():
    y={k:NodeRoundInput(tuple(person(e.entity_id,2,2,0) for e in v.entities)) for k,v in x.items()};s=H((12,12,40));b=paid(s.start(y));s.rec();s.move();return "nothing listed in discontinued_recognitions; (preservation, operating) before",b,"after",paid(s.h.run_round(2,y))
T("undisclosed operating loss",n4)
def n5(): s=H((6,3,20));b=s.start();s.rec();s.move();r=s.h.run_round(2,x);return "plan 'unchanged' accepted; before",paid(b),paid(b,"sib"),"after",paid(r),paid(r,"sib")
T("false projection",n5)
def n6(): s=H(mid=True);s.start();p=TopologyHandoffPlan("sub","child","group",{"x":"y"});s.move(p);return "ok",paid(s.h.run_round(2,x))
T("move under a holon with no commons",n6)
print("--- new: approvals")
T("names only, no votes",lambda:a2(("P1","P2"),()))
T("claimant sits as dissenter",lambda:a2(("P1","P2"),pv("P1","P2")+(PanelVote("a",False),)))
T("claimant sits as alternate",lambda:a2(("P1","P2"),(PanelVote("P1",True,alternate_id="a"),PanelVote("P2",True))))
T("conflicted voters counted",lambda:a2(("P1","P2"),(PanelVote("P1",True,conflicted=True),PanelVote("P2",True,conflicted=True))))
T("3 of 5 voted no",lambda:a2(("P1","P2"),pv("P1","P2")+tuple(PanelVote(i,False) for i in("P7","P8","P9"))))
def n7(): s=H(roster=());s.start();s.rec();a=appr(s.h,PL());s.move(a=a);return "empty roster: ACCEPTED",a[0].voters
T("empty roster",n7)
def n8(): s=H();s.start();s.rec();a=appr(s.h,PL());s.move(a=a);b=list(a);b[0]=replace(b[0],votes=(PanelVote("P1",False),PanelVote("P2",False)));s.move(a=b);return "retry with votes flipped to NO accepted as identical"
T("mutated votes on retry",n8)
print("--- new: orders and bars")
def o1():
    s=H((6,6,5));s.start();cid=case(s,"root");s.h.issue_panel_order("ro",cid,{("sub","a"):F(0),("sub","b"):F(0),("child","c"):F(2),("sib","sx"):F(1),("root","r0"):F(2)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec()
    q0=[c.case_id for c,_ in s.h.tree.review_queue()];s.move(PL(affected_orders=(AO("ro","root"),)));q=[c.case_id for c,_ in s.h.tree.review_queue()];r=s.h.run_round(2,x);return "recorded",s.h.store.load_affected_orders()[0]["status"],"| review queue before/after",q0,q,"| next round root order applied:",r.nodes["root"].panel_order_applied,paid(r)
T("'inapplicable' order",o1)
def o2(): s=H((6,6,5));s.start();s.h.issue_panel_order("ro",case(s,"root"),{("sub","a"):F(1)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec();s.move(PL(affected_orders=(AO("ro","nowhere",status="nothing to see"),)));return s.h.store.load_affected_orders()
T("arbitrary disposition",o2)
def shortage(ext=("EXT",),roster=None): 
    s=H((3,6,20),ext=ext) if roster is None else H((3,6,20),ext=ext,roster=roster);s.start();s.rec();s.move();return s,case(s)
def b1(): s,c=shortage();return "ACCEPTED",s.h.complete_review(c,"ok",(PanelVote("P1",True,alternate_id="a"),PanelVote("P2",True)),{"P1","P2","a"}).voters
T("barred claimant as alternate reviewer",b1)
def b2(): s,c=shortage(ext=("a","EXT"));s.h.update_roster(("P1",));return [(r.recipient_id,r.status.value) for r in s.h.store.load_referrals()],"a in persisted bars:", "a" in s.h.store.load_review_bars()[c]
T("referral recipient",b2)
def b3():
    s,c=shortage();s.h.close();q=sqlite3.connect(s.d/"a.db");q.execute("delete from review_bars");q.commit();q.close();s.open();return "bars deleted, booted; a,b now close the case:",s.h.complete_review(c,"ok",pv("a","b"),{"a","b"}).voters
T("bars table deleted",b3)
print("--- RC3: preservation")
def e1():
    s=H();b=s.start();s.rec(existing=False);s.move();return "ACCEPTED"
T("existing member unrecognized",e1)
def e2():
    y={**x,"sub":NodeRoundInput()};s=H();b=s.start(y);s.move();r=s.h.run_round(2,y);return "moved an empty holon, sib has no recognition log: ACCEPTED; sx before",paid(b,"sib"),"after",paid(r,"sib"),"cases",[c.case_id for n in s.h.tree.state.nodes.values() for c in n.open_cases]
T("move of a holon with no claimants",e2)
def e3():
    s=H((6,1,20));b=s.start();s.rec(sxamt=F(1));q=b.nodes["sib"].awards["sx"];s.move();return "sx need 2, delivered",str(q.preservation),"in a shortage; sib recognized only 1: ACCEPTED; recognized now",str(s.h.run_round(2,x).nodes["sib"].awards["sx"].recognized),"was",str(q.recognized)
T("existing member short last round",e3)
def e4():
    y={k:NodeRoundInput(tuple(person(e.entity_id,2,2,0) for e in v.entities)) for k,v in x.items()};s=H((12,12,40));b=s.start(y);s.rec(classes=(NeedClass.PRESERVATION,));s.move(PL(discontinued_recognitions=("sub/a:a-job","sub/b:b-job","a-job","b-job","work")+tuple(d.obligation_id for d in s.h.tree.topology.nodes["child"].authority.log if d.need_class is NeedClass.OPERATING)));r=s.h.run_round(2,y);return "movers' loss disclosed, sx's not: ACCEPTED; sx (pres, op)",paid(b,"sib"),"->",paid(r,"sib")
T("existing member's operating loss undisclosed",e4)
print("--- RC3: dry run")
def d1(inp,claim,fl=(6,3,20)):
    s=H(fl);b=s.start();s.rec();p=TopologyHandoffPlan("sub","child","sib",claim);k=compute_state_digest(s.h.tree);s.move(p,dry_run_inputs=inp);r=s.h.run_round(2,x);return "ACCEPTED",paid(b),paid(b,"sib"),"->",paid(r),paid(r,"sib")
T("false 'unchanged', no dry run supplied",lambda:d1(None,{"sub":"unchanged"}))
T("false 'unchanged', dry run supplied",lambda:d1(x,{"sub":"unchanged"}))
T("false text 'no change', dry run supplied",lambda:d1(x,{"sub":"no change"}))
T("only an unrelated node listed, dry run supplied",lambda:d1(x,{"root":"unchanged"}))
T("true 'unchanged', dry run supplied",lambda:d1(x,{"sub":"unchanged","sib":"unchanged"},(6,6,20)))
T("wrong dry-run inputs",lambda:d1({},{"sub":"unchanged"},(6,6,20)))
print("--- RC3: orders")
def mk2(): return HolonTree(Holon("root",(Holon("child",(Holon("sub"),),commons(100,flow=6)),Holon("far",(),commons(100,flow=1)),Holon("sib",(),commons(100,flow=6))),commons(100,flow=40)))
def r1():
    s=H.__new__(H);s.d=Path(tempfile.mkdtemp());s.roster=tuple(f"P{i}" for i in range(1,9));z={**x,"far":NodeRoundInput((person("f1",2,0,0),person("f2",2,0,0)))}
    s.h=StageGHost.open(mk2,s.d/"a.db",s.d/"c.json",s.roster,("EXT",));s.start(z);s.h.issue_panel_order("far_order",case(s,"far"),{("far","f1"):F(1,2),("far","f2"):F(1,2)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec()
    det=detect_affected_orders(s.h.tree,"sub","child","sib");s.move(PL(affected_orders=(AO("far_order","far"),)));r=s.h.run_round(2,z);return "affected orders per host:",det,"| ACCEPTED; far_order withdrawn:", "far_order" in s.h.tree.withdrawals,"applied",r.nodes["far"].panel_order_applied,"| audit",[e.payload for e in s.h.store.load_audit_chain() if "order" in e.kind and "referred" in e.kind]
T("plan sets aside an unrelated order",r1)
def r1c():
    s=H.__new__(H);s.d=Path(tempfile.mkdtemp());s.roster=tuple(f"P{i}" for i in range(1,9));z={**x,"far":NodeRoundInput((person("f1",2,0,0),person("f2",2,0,0)))}
    s.h=StageGHost.open(mk2,s.d/"a.db",s.d/"c.json",s.roster,("EXT",));s.start(z);s.h.issue_panel_order("far_order",case(s,"far"),{("far","f1"):F(1,2),("far","f2"):F(1,2)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec();s.move();return "applied",s.h.run_round(2,z).nodes["far"].panel_order_applied
T("control: same order, not listed",r1c)
def r2(st):
    s=H((3,6,20));s.start();s.h.issue_panel_order("o",case(s),{("sub","a"):F(2),("sub","b"):F(1),("child","c"):F(0)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec();q0=[c.case_id for c,_ in s.h.tree.review_queue()];s.move(TopologyHandoffPlan("sub","child","sib",{"sub":"improves"},affected_orders=(AO("o","child",status=st),)),dry_run_inputs=x);q1=[c.case_id for c,_ in s.h.tree.review_queue()];r=s.h.run_round(2,x);return st,"| review queue",q0,"->",q1,"| referrals",len(s.h.store.load_referrals()),"| next round applied",r.nodes["child"].panel_order_applied
T("set aside: review queued?",lambda:r2("set_aside_for_independent_review"));T("claims still_applies",lambda:r2("still_applies"))
def r3(): s=H();s.start();s.rec();s.move(PL(affected_orders=(AO("ghost","x"),)));return "nonexistent order ACCEPTED; withdrawals",list(s.h.tree.withdrawals)
T("nonexistent order",r3)
def r4():
    s=H((6,6,5));s.start();s.h.issue_panel_order("ro",case(s,"root"),{("sub","a"):F(0),("sub","b"):F(0),("child","c"):F(1),("sib","sx"):F(1),("root","r0"):F(1)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.h.run_round(2,x);c=[c.case_id for c,_ in s.h.tree.review_queue()];s.rec();s.move(PL(affected_orders=(AO("ro","root"),)));return "applied order set aside; new review cases",[q.case_id for q,_ in s.h.tree.review_queue() if q.case_id not in c],"(existing",c,"); audit",[e.payload["status"] for e in s.h.store.load_audit_chain() if e.kind=="affected_order_referred"]
T("active order set aside",r4)

print("--- RC4: orders")
def setaside(n="child"):
    s=H((3,6,20));s.start();s.h.issue_panel_order("o",case(s),{("sub","a"):F(2),("sub","b"):F(1),("child","c"):F(0)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec();r=s.move(PL(affected_orders=(AO("o","child"),)));return s,r
def f1():
    s,r=setaside();q=[t for t in s.h.store.load_referrals() if t.referral_id.startswith("sg06")][0];a=s.h.acknowledge_referral(q.referral_id,q.recipient_id,q.referral_digest);return q.trigger.value,q.recipient_id,"due after",q.due_after_round,"| withdrawal round",s.h.tree.withdrawals["o"].round_num,"| acknowledged",a.recipient_id
T("set-aside referral",f1)
def f2(st,first,last,rounds=1):
    s=H((3,6,20));s.start();s.h.issue_panel_order("o",case(s),{("sub","a"):F(1),("sub","b"):F(1),("child","c"):F(1)},"w",pv("P1","P2"),{"P1","P2"},first,last)
    for i in range(2,rounds+1): s.h.run_round(i,x)
    s.rec();p=() if st is None else (AO("o","child",status=st),);s.move(PL(affected_orders=p));return "ACCEPTED; withdrawn","o" in s.h.tree.withdrawals,"referrals",[r.referral_id for r in s.h.store.load_referrals()]
T("expired order, not listed",lambda:f2(None,2,2,3));T("expired order, still_applies",lambda:f2("still_applies",2,2,3));T("expired order, set aside",lambda:f2("set_aside_for_independent_review",2,2,3))
def f3(st):
    s=H((6,6,5));s.start();s.h.issue_panel_order("ro",case(s,"root"),{("sub","a"):F(1),("sub","b"):F(1),("child","c"):F(1),("sib","sx"):F(1),("root","r0"):F(1)},"w",pv("P1","P2"),{"P1","P2"},4,8);s.rec();s.move(PL(affected_orders=(AO("ro","root",status=st),)))
    for i in(2,3,4): r=s.h.run_round(i,x)
    return st,"ACCEPTED; round 4 applied",r.nodes["root"].panel_order_applied
T("order starting in round 4",lambda:f3("still_applies"));T("order starting in round 4",lambda:f3("set_aside_for_independent_review"))
def f3c():
    s=H((6,6,5));s.start();s.h.issue_panel_order("ro",case(s,"root"),{("sub","a"):F(1),("sub","b"):F(1),("child","c"):F(1),("sib","sx"):F(1),("root","r0"):F(1)},"w",pv("P1","P2"),{"P1","P2"},4,8)
    s.rec();
    t=reparent_tree(s.h.tree,"sub","sib")
    for i in(2,3,4): r=t.run_round(i,x)
    return "if simply left alone after the move, round 4 applies",r.nodes["root"].panel_order_applied,r.nodes["root"].panel_order_set_aside
from stage_g.topology import reparent_tree
T("control",f3c)
def f4():
    s,r=setaside();c="child:standing_shortage:r1";k=[(q.case_id,q.trigger.value,q.due_after_round) for q in s.h.store.load_referrals()]
    n=s.h.update_roster(());e=s.h.tree.review_eligibility(c,());return "existing",k,"| roster now empty: escalate_now",e["escalate_now"],"due",e["referral"] and e["referral"]["due_after_round"],"| new referrals",[(q.referral_id,q.due_after_round) for q in n]
T("genuine exhaustion after set-aside",f4)
def f5():
    s=H((6,1,20),ext=("a","EXT"));y={**x,"sib":NodeRoundInput((person("sx",2,0,0),person("sy",2,0,0)))};s.start(y);s.h.issue_panel_order("so",case(s,"sib"),{("sib","sx"):F(1),("sib","sy"):F(0)},"w",pv("b","P2"),{"b","P2"},2,6);s.rec();s.move(PL(affected_orders=(AO("so","sib"),)));q=[t for t in s.h.store.load_referrals() if t.referral_id.startswith("sg06")][0];return "order at sib set aside; review sent to",q.recipient_id,"who now lives in sib's subtree:","a" in s.h.tree._stakeholders("sib")
T("review recipient is a mover",f5)
def f6():
    s=H((3,6,20),ext=("X1","EXT"));s.start();cid=case(s);from stage_f.coupling import ContinuityException as CE
    s.h.register_loss("L",F(1),"preservation units","fnd",("doc",),2,"child","lab",True,pv("J1","J2"),{"J1","J2"})
    e=CE(F(1),"fnd","doc","lab",True,True,pv("X1","X2"),frozenset({"X1","X2"}),"L")
    s.h.issue_panel_order("o",cid,{("sub","a"):F(1),("sub","b"):F(1),("child","c"):F(0)},"w",pv("P1","P2"),{"P1","P2"},2,6,e);s.rec();s.move(PL(affected_orders=(AO("o","child"),)));q=[t for t in s.h.store.load_referrals() if t.referral_id.startswith("sg06")][0];return "order's own exception panel:",s.h.tree.orders[0].exception_seats,"; review sent to",q.recipient_id
T("review recipient sat on the order's exception panel",f6)
print("--- RC4: recognition")
from stage_f.recognition import SharedClaim
def g1():
    y={**x,"sib":NodeRoundInput((person("sx",2,0,0),),claims=(SharedClaim("d1","sx","sx",NeedClass.PRESERVATION,"custom-duty",F(2)),))};s=H();b=s.start(y);s.rec();h=[d.obligation_id for d in s.h.tree.topology.nodes["sib"].authority.log if d.claimant==("sib","sx")];s.move();return "sib recognized",h,"ACCEPTED",paid(s.h.run_round(2,y),"sib")
T("member with a custom obligation id, fully recognized",g1)
def g2():
    y={k:NodeRoundInput(tuple(person(e.entity_id,2,2,0) for e in v.entities)) for k,v in x.items()};s=H((12,12,40));s.start(y);s.rec();n=s.h.tree.topology.nodes["sib"].authority
    src=[d for d in s.h.tree.topology.nodes["root"].authority.log if d.need_class is NeedClass.OPERATING and d.claimant[0] in("sub","sib")]
    for d in src: n.review(d.claimant,d.need_class,d.obligation_id,d.amount,evidence(d.amount,floor=F(0)),REVIEWERS,REVIEW_VOTES,2,d.assignment_id,d.commitment_id,F(0),valid_through=10**6)
    s.h.persist_recognition();s.move();return "operating floors were",sorted({str(d.floor) for d in src}),"recognized with floor 0, nothing disclosed: ACCEPTED"
T("operating floor removed",g2)
def g3():
    s,r=setaside();s.h.close();s.open();p=PL(affected_orders=(AO("o","child"),));return "projection in receipt",dict(r.host_projected_settlement),"| verify",s.h.verify_host()
T("receipt + reboot after set-aside",g3)
def g4():
    s=H();s.start();s.rec();p=s.honest(PL());a=appr(s.h,p);r=s.h.apply_topology_handoff(p,a,"h",dry_run_inputs=x);s.h.close();s.open();return "same receipt after reboot",s.h.apply_topology_handoff(p,a,"h")==r
T("handoff retry after reboot",g4)
def g5(): 
    s=H();recognize(s.h.tree,x);s.h.persist_recognition();s.inp=x;p=TopologyHandoffPlan("sub","child","sib",{"sub":"unchanged"});s.h.apply_topology_handoff(p,appr(s.h,p),"h");return "ACCEPTED"
T("handoff before round 1, sib without log",g5)
print("--- RC4: restart after referral activity")
import json
def side(s): j=json.loads((s.d/"c.json").read_text());return "sidecar seq",j["seq"],"epoch seq",s.h.store.last_committed_round()-s.h.store.epoch_base_round()
def h1(): 
    s,r=setaside();z=side(s);s.h.close();s.open();return z,"rebooted"
T("set-aside handoff, then restart",h1)
def h2():
    s=H((3,6,20),roster=());s.roster=tuple(f"P{i}" for i in range(1,9));s.start();ref=s.h.store.load_referrals()[0];s.h.authorized_roster=s.roster;s.rec();s.move();s.h.run_round(2,x);a=side(s);s.h.acknowledge_referral(ref.referral_id,ref.recipient_id,ref.referral_digest);b=side(s);print("   before ack",a,"after ack",b);s.h.close();s.open();return "rebooted"
T("no set-aside: ordinary ack one round after a handoff, then restart",h2)
def h3():
    s,r=setaside();s.h.run_round(2,x);z=side(s);s.h.close();s.open();return z,"rebooted"
T("set-aside handoff, one more round, then restart",h3)
print("--- RC5: recognition log outside a handoff")
def k1():
    s=H();b=s.start();s.h.ensure_authority("sib");r=s.h.run_round(2,x);return "no handoff at all; sx before",paid(b,"sib"),"after",paid(r,"sib"),"cases",[c.case_id for n in s.h.tree.state.nodes.values() for c in n.open_cases]
T("ensure_authority('sib'), then an ordinary round",k1)
def k2():
    s=H();b=s.start();s.rec(existing=False)
    try:s.move();m="accepted"
    except TopologyHandoffError:m="refused"
    r=s.h.run_round(2,x);return "movers recognized first, handoff",m,"; then an ordinary round: sx",paid(b,"sib"),"->",paid(r,"sib")
T("refused handoff leaves log behind",k2)
print("--- RC5: failure timing")
def m1(pt):
    s=H((3,6,20));s.start();s.h.issue_panel_order("o",case(s),{("sub","a"):F(2),("sub","b"):F(1),("child","c"):F(0)},"w",pv("P1","P2"),{"P1","P2"},2,6);s.rec();p=s.honest(PL(affected_orders=(AO("o","child"),)));a=appr(s.h,p)
    if pt=="transport":
        def bad(r): raise IOError("down")
        s.h.referrals.transport=bad
        try:s.h.apply_topology_handoff(p,a,"h",dry_run_inputs=x)
        except IOError:pass
    else:
        def k(z):
            if z==pt: raise CrashInjected(z)
        try:s.h.apply_topology_handoff(p,a,"h",dry_run_inputs=x,crash_hook=k)
        except CrashInjected:pass
    s.h.close();s.open();r=s.h.apply_topology_handoff(p,a,"h",dry_run_inputs=x);s.h.close();s.open();s.h.run_round(2,x);s.h.close();s.open()
    return "epoch",s.h.store.current_epoch(),[(q.status.value) for q in s.h.store.load_referrals()],s.h.verify_host()
for pt in("before_publish","mid_write","after_publish","transport"): T("set-aside handoff + "+pt+", restart, retry, restart",lambda:m1(pt))
def m2():
    s=H();s.start();s.rec();s.move();p=TopologyHandoffPlan("sub","sib","child",{"x":"y"})
    def k(z):
        if z=="after_publish": raise CrashInjected(z)
    try:s.move(p,tx="h2",crash_hook=k)
    except CrashInjected:pass
    s.h.close();s.open();return "epoch",s.h.store.current_epoch(),s.h.verify_host()
T("second back-to-back handoff crashes after commit",m2)
def m3():
    import shutil
    s=H();s.start();s.rec();s.h.close();shutil.copy(s.d/"a.db",s.d/"old.db");s.open();s.move();s.move(TopologyHandoffPlan("sub","sib","child",{"x":"y"}),tx="h2");s.h.close()
    for e in("-wal","-shm"): (Path(str(s.d/"a.db")+e)).unlink(missing_ok=True)
    shutil.copy(s.d/"old.db",s.d/"a.db");s.open();return "OLD DATABASE ACCEPTED, epoch",s.h.store.current_epoch()
T("database rolled back past two handoffs (same topology hash)",m3)
def m4():
    s=H((3,6,20));s.start();s.h.issue_panel_order("o",case(s),{("sub","a"):F(2),("sub","b"):F(1),("child","c"):F(0)},"w",pv("P1","P2"),{"P1","P2"},2,9);r2=s.h.run_round(2,x);r3=s.h.run_round(3,x);s.rec();
    a=(r2.nodes["child"].panel_order_applied,r3.nodes["child"].panel_order_applied)
    try:s.move(PL(affected_orders=(AO("o","child",status="still_applies"),)));return a,"still_applies ACCEPTED"
    except TopologyHandoffError as e:return "applied r2/r3",a,"; still_applies refused"
T("order paused for an overdue review",m4)
print("--- RC6: first recognition log")
sp=lambda d,amt=None,fl=None,r=2:(d.claimant,d.need_class,d.obligation_id,amt or d.amount,evidence(amt or d.amount,floor=d.floor if fl is None else fl),REVIEWERS,REVIEW_VOTES,r,d.assignment_id,d.commitment_id,d.floor if fl is None else fl,10**6)
def logs(s): R=s.h.tree.topology.nodes["root"].authority.log;return {(d.claimant[1],d.need_class.value):d for d in R}
def z(f,inp=x,fl=(6,6,20)):
    s=H(fl);b=s.start(inp);D=logs(s);dg=compute_state_digest(s.h.tree);a0=s.h.store.last_audit_entry().seq
    try:f(s,D);m="ACCEPTED"
    except (ValueError,RuntimeError,IOError) as e:m="refused: "+type(e).__name__;assert compute_state_digest(s.h.tree)==dg and s.h.store.last_audit_entry().seq==a0,"traces left"
    s.h.close();s.open();r=s.h.run_round(2,inp);return m,"sx",paid(b,"sib"),"->",paid(r,"sib"),s.h.verify_host()
P="preservation"
T("movers only",lambda:z(lambda s,D:s.h.ensure_authority("sib",initial_reviews=[sp(D["a",P]),sp(D["b",P])])))
T("sx at half",lambda:z(lambda s,D:s.h.ensure_authority("sib",initial_reviews=[sp(D["sx",P],F(1))])))
T("sx future-dated",lambda:z(lambda s,D:s.h.ensure_authority("sib",initial_reviews=[sp(D["sx",P],r=9)])))
T("sx full, one step",lambda:z(lambda s,D:s.h.ensure_authority("sib",initial_reviews=[sp(D["sx",P])])))
T("review_recognition: mover first",lambda:z(lambda s,D:s.h.review_recognition("sib",*sp(D["a",P]))))
T("review_recognition: sx full",lambda:z(lambda s,D:s.h.review_recognition("sib",*sp(D["sx",P]))))
T("quorum too high to recognize sx",lambda:z(lambda s,D:s.h.ensure_authority("sib",quorum=3,initial_reviews=[sp(D["sx",P])])))
def boom(s,D):
    def bad(*a,**k): raise IOError("disk")
    o=s.h.store.persist_side_state;s.h.store.persist_side_state=bad
    try:s.h.ensure_authority("sib",initial_reviews=[sp(D["sx",P])])
    finally:s.h.store.persist_side_state=o
T("write fails while creating",lambda:z(boom))
Y={k:NodeRoundInput(tuple(person(e.entity_id,2,2,0) for e in v.entities)) for k,v in x.items()}
T("preservation only, sx also has operating",lambda:z(lambda s,D:s.h.ensure_authority("sib",initial_reviews=[sp(D["sx",P])]),Y,(12,12,40)))
def op():
    s=H((12,12,40));s.start(Y);D=logs(s);s.h.ensure_authority("sib",initial_reviews=[sp(D[k,P]) for k in("sx","a","b")]);s.h.run_round(2,Y);s.move();return "ACCEPTED undisclosed"
T("...then a round, then a handoff without disclosing it",op)
