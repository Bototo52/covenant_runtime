"""Run with python3 -B boundaries.py PATH_TO_EXTRACTED_RC2_ROOT."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import TestStageGSG07, StageGHost, _pv, F, PanelVote, TopologyHandoffPlan
cid='sg07_case:recognition:preservation:sub/alice:preservation'
def check(mode):
    t=TestStageGSG07()
    t.setUp()
    def mk():
        from tests.test_stage_g_sg07 import HolonTree,Holon,commons
        return HolonTree(Holon("root", (
            Holon("left", (Holon("sub"), Holon("peer")), commons(100, flow=4)),
            Holon("ctrl", (Holon("mover"),), commons(100, flow=4)),
        ), commons(100, flow=12)))
    def op():
        recipients=() if mode=='no_route' else ('EXT1','EXT2') if mode=='lost_route' else ('EXT1','EXT2','EXT3')
        return StageGHost.open(mk if mode=="preview" else t._make_a01_tree,t.db,t.cp,t.ROSTER,recipients,
            emergency_roster=('EM1','EM2','EM3','EM4','EM5'),emergency_cap_fraction=F(1,2))
    h=op()
    def run(i,ts,s=None):
        return h.run_round(i,t._make_a01_inputs(alice_sponsor=s),transaction_id=f'r{i}',as_of_ts=ts).nodes['sub'].awards['alice'].preservation
    def case():return h.independence_status()['cases'][cid]
    try:
        t._register_a01(h)
        run(1,0)
        run(2,10,'R_A1')
        if mode=='preview':
            run(3,13)
            plan=TopologyHandoffPlan('mover','ctrl','left',{'mover':'unchanged','peer':'unchanged','sub':'unchanged','ctrl':'unchanged'})
            inputs=t._make_a01_inputs()
            prev=h.preview_topology_handoff(plan,inputs,as_of_ts=14)
            print('round4 preview',prev['awards_summary']['sub']['alice'])
            from tests.test_stage_g_sg07 import _build_approvals
            from stage_g.topology import TopologyHandoffError
            try:
                h.apply_topology_handoff(plan,_build_approvals(h,plan),'incorrect',dry_run_inputs=inputs,as_of_ts=14,expected_preview_digest=prev["preview_digest"])
            except TopologyHandoffError as exc:
                assert "does not match dry run" in str(exc)
            else:
                raise AssertionError("incorrect unchanged plan accepted")
            assert prev["awards_summary"]["sub"]["alice"]==("0","0")
            plan=TopologyHandoffPlan('mover','ctrl','left',prev["projected_settlement"])
            prev=h.preview_topology_handoff(plan,inputs,as_of_ts=14)
            receipt=h.apply_topology_handoff(plan,_build_approvals(h,plan),'handoff',dry_run_inputs=inputs,as_of_ts=14,expected_preview_digest=prev['preview_digest'])
            print('receipt',str(receipt.host_projected_settlement)[:350])
            h.close()
            h=op()
            pay=run(4,14)
            print('round4 actual',pay)
            return pay==F(prev['awards_summary']['sub']['alice'][0])
        if mode=='lost_route':
            run(3,13,'EXT1')
            print(mode,'round3',case().status,'alternate due',case().alt_due_before_round)
            paid=run(4,14,'EXT2')
            print(mode,'round4',case().status,'paid',paid)
            h.close()
            h=op()
            print(mode,'restart',case().status)
            return paid==0
        if mode in ('round','round_reboot','round_conflict','no_route','no_grant'):
            run(3,13)
            before=run(4,14)
            print(mode,'round4',case().status,'paid',before)
            if mode=='no_route':
                print('no_route round5', run(5,15),case().status,'alternate due',case().alt_due_before_round)
                return before==0
            assert before==0 and case().status=='hard_stop_withheld'
            if mode=='no_grant':return run(5,15)==0
            i,ts=5,15
        else:
            h.advance_clock(82)
            i,ts=3,83
        votes=_pv('EM1','EM2')
        if mode=='tie':votes=_pv('EM1','EM2','EM3')+(PanelVote('EM4',False),PanelVote('EM5',False))
        g=h.authorize_emergency_preservation(cid,votes,interval_round=i,as_of_ts=ts)
        if mode=='round_reboot':
            h.close()
            h=op()
        paid=run(i,ts+1,'EM1' if mode in ('round_conflict','tie') else None)
        h.close()
        h=op()
        stored=h.independence_status()['grants'][g.grant_id]
        print(mode,'round',i,'cap',g.cap_amount,'paid',paid,'grant after reboot',stored.status,'voters',stored.authorized_voters)
        return paid==(0 if mode in ('round_conflict','tie') else F(1,2))
    finally:
        h.close()
        t.tearDown()
failed=[]
for name in ['elapsed','no_grant','round','round_reboot','round_conflict','no_route','lost_route','tie','preview']:
    if not check(name): failed.append(name)
print('Different from proposed expectations:',failed)
sys.exit(int(bool(failed)))
