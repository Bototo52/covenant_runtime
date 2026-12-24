"""Run with python3 -B handoff.py PATH_TO_EXTRACTED_RC5_ROOT."""
from pathlib import Path
import sys,tempfile
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import (StageGHost,HolonTree,Holon,commons,NodeRoundInput,
    _ent,_ev,_vp,_pv,F,NeedClass,TopologyHandoffPlan,_build_approvals)
def mk():
    return HolonTree(Holon("root",(Holon("left",(Holon("sub"),Holon("peer")),commons(100,flow=8)),),commons(100,flow=10)))
def check(move,grant,reboot):
    with tempfile.TemporaryDirectory() as td:
        def op():
            return StageGHost.open(mk,Path(td)/'h.db',Path(td)/'cp.json',tuple('J'+str(i) for i in range(16)),('E1','E2'),
                emergency_roster=('M1','M2'),emergency_cap_fraction=F(1,2))
        h=op()
        try:
            for node in ('root','left'):
                x,y=node+'1',node+'2'
                h.review_recognition(node,('sub','alice'),NeedClass.PRESERVATION,'sub/alice:preservation',F(2),
                    _ev(F(2)),[_vp(x),_vp(y)],_pv(x,y),0)
            inputs={'sub':NodeRoundInput((_ent('alice',2),),sponsors={'alice':'root1'})}
            h.run_round(1,inputs,transaction_id='r1',as_of_ts=10)
            h.advance_clock(82)
            if grant:
                g=h.authorize_emergency_preservation('sg07_case:recognition:preservation:sub/alice:preservation',
                    _pv('M1','M2'),interval_round=2,as_of_ts=83)
            preview=None
            if move:
                plan=TopologyHandoffPlan('sub','left','root',{})
                prev=h.preview_topology_handoff(plan,inputs,as_of_ts=84)
                plan=TopologyHandoffPlan('sub','left','root',prev['projected_settlement'])
                prev=h.preview_topology_handoff(plan,inputs,as_of_ts=84)
                preview=prev['awards_summary']['sub']['alice'][0]
                h.apply_topology_handoff(plan,_build_approvals(h,plan),'h1',dry_run_inputs=inputs,
                    as_of_ts=84,expected_preview_digest=prev['preview_digest'])
            if reboot:
                h.close()
                h=op()
            paid=h.run_round(2,inputs,transaction_id='r2',as_of_ts=84).nodes['sub'].awards['alice'].preservation
            h.close()
            h=op()
            assert h.verify_host()==[]
            again=h.run_round(2,inputs,transaction_id='r2',as_of_ts=84).nodes['sub'].awards['alice'].preservation
            assert again==paid
            saved=h.independence_status()['grants'][g.grant_id] if grant else None
            print('move',move,'grant',grant,'restart',reboot,'preview',preview,'paid',paid,
                  'scope',saved.authority_scope if grant else None,'status',saved.status if grant else None,
                  'attributed',saved.attributed_amount if grant else None)
            return (paid==0 if not grant else paid==F(saved.attributed_amount))
        finally:h.close()
results=[check(m,g,r) for r in (False,True) for m in (False,True) for g in (False,True)]
sys.exit(int(not all(results)))
