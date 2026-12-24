"""Run with python3 -B multiple.py PATH_TO_EXTRACTED_RC7_ROOT."""
from pathlib import Path
import sys,tempfile
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import (StageGHost,HolonTree,Holon,commons,NodeRoundInput,
    PanelVote,_ent,_ev,_vp,_pv,F,NeedClass,TopologyHandoffPlan,_build_approvals)
def mk():
    return HolonTree(Holon("root",(Holon("left",(Holon("sub"),Holon("peer")),commons(100,flow=8)),),commons(100,flow=10)))
def check(stake):
    move=grant=reboot=True
    with tempfile.TemporaryDirectory() as td:
        def op():
            return StageGHost.open(mk,Path(td)/'h.db',Path(td)/'cp.json',tuple('J'+str(i) for i in range(16)),('E1','E2'),
                emergency_roster=tuple('M'+str(i) for i in range(1,10)),emergency_cap_fraction=F(1,2))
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
                    _pv('M1','M2')+(PanelVote('M3',False),),interval_round=2,as_of_ts=83)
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
            from stage_g.independence import SG07Error
            second=h.revalidate_emergency_preservation(g.grant_id,_pv('M4','M5')+(PanelVote('M6',False),),requested_cap=F(3,4),as_of_ts=85)
            plan=TopologyHandoffPlan('sub','root','left',{})
            prev=h.preview_topology_handoff(plan,inputs,as_of_ts=86)
            plan=TopologyHandoffPlan('sub','root','left',prev['projected_settlement'])
            prev=h.preview_topology_handoff(plan,inputs,as_of_ts=86)
            h.apply_topology_handoff(plan,_build_approvals(h,plan),'h2',dry_run_inputs=inputs,
                as_of_ts=86,expected_preview_digest=prev['preview_digest'])
            try:
                h.revalidate_emergency_preservation(g.grant_id,_pv('M7')+(PanelVote('M9',False),),as_of_ts=87)
            except SG07Error:pass
            else:raise AssertionError('tie accepted')
            h.close()
            h=op()
            assert h.independence_status()['grants'][g.grant_id].ballot_history==second.ballot_history
            third=h.revalidate_emergency_preservation(g.grant_id,_pv('M7','M8')+(PanelVote('M9',False),),as_of_ts=88)
            hist=third.ballot_history
            assert len(hist)==3 and hist[:2]==second.ballot_history and hist[:1]==g.ballot_history
            assert [b.no_voters for b in hist]==[('M3',),('M6',),('M9',)]
            assert [F(b.cap_amount) for b in hist]==[1,F(3,4),F(3,4)]
            assert [b.seq for b in hist]==[1,2,3]
            inp={'sub':NodeRoundInput((_ent('alice',2),),sponsors={'alice':stake})}
            for _ in range(2):
                h.close()
                h=op()
                assert h.verify_host()==[]
                paid=h.run_round(2,inp,transaction_id='r2',as_of_ts=89).nodes['sub'].awards['alice'].preservation
                assert paid==(0 if stake=='M7' else F(3,4))
                saved=h.independence_status()['grants'][g.grant_id]
                assert saved.ballot_history==hist and saved.original_no_voters==('M3',)
                assert F(saved.attributed_amount)==paid
                assert len([e for e in h.store.load_audit_chain() if e.kind=='emergency_preservation_revalidated'])==2
            print(stake,paid,saved.status,[b.no_voters for b in hist])
        finally:h.close()
for name in ('M1','M4','M7','M9'):
    check(name)
