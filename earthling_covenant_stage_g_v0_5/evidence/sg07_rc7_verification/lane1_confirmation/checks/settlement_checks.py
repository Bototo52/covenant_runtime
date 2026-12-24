"""Invoke with python3 -B settlement_checks.py PATH_TO_EXTRACTED_RC1_ROOT."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import TestStageGSG07,StageGHost,_pv,_ev,_vp,F,NeedClass,SG07Error
cid="sg07_case:recognition:preservation:sub/alice:preservation"
failed=[]
def check(mode):
    t=TestStageGSG07()
    t.setUp()
    def op():
        return StageGHost.open(t._make_a01_tree,t.db,t.cp,t.ROSTER,("EXT1","EXT2","EXT3"),
            emergency_roster=('EM1','EM2','EM3'),emergency_cap_fraction=F(1,2))
    h=op()
    def run(i,s=None,ts=None):
        return h.run_round(i,t._make_a01_inputs(alice_sponsor=s),transaction_id=f'r{i}',
                           as_of_ts=ts).nodes['sub'].awards['alice'].preservation
    def case():
        return h.independence_status()['cases'][cid]
    try:
        t._register_a01(h)
        run(1,None,0)
        run(2,'R_A1',10)
        assert len(case().record_ids)==2 and case().alt_deadline_ts==82
        if mode in ('clock','elapsed'):
            try:
                for i in range(3,7):
                    paid=run(i,None,None if mode=='clock' else 10+i)
            except (ValueError,SG07Error) as e:
                return 'round rejected, inspect reason: '+str(e),None
            return f"r6 paid={paid} status={case().status} time={h.independence_status()['last_ts']}",case().status!='open'
        if mode in ('left_only','no_replacement','both'):
            h.advance_clock(82)
            for n in {'left_only':['left'],'both':['left','root'],'no_replacement':[]}[mode]:
                d=h.appeal_recognition(n,('sub','alice'),NeedClass.PRESERVATION,'sub/alice:preservation',
                  F(1),_ev(F(1),attested_by='newlab'+n),[_vp(n+'N1'),_vp(n+'N2')],_pv(n+'N1',n+'N2'),3)
                assert d.status.name=='RECOGNIZED'
            h.close()
            h=op()
            pay=run(3,None,85)
            return f"status={case().status} after_restart_paid={pay}",pay==int(mode=='both')
        if mode=='prior_stake':
            run(3,'EM1',40)
        if mode!='early':
            h.advance_clock(82)
        i={'prior_stake':4,'past':1}.get(mode,3)
        try:
            g=h.authorize_emergency_preservation(cid,_pv('EM1','EM2'),interval_round=i,as_of_ts=83 if mode!='early' else 11)
        except (SG07Error,ValueError) as e:
            return f"rejected: {e}",mode in ('early','past','prior_stake')
        if mode in ('early','past'):
            return f"accepted interval={i} status={case().status} consumed={case().emergency_grant_used}",False
        pay=run(i,'EM1' if mode=='incoming_stake' else None,84)
        return f"voters={g.authorized_voters} paid={pay}",pay==(F(1,2) if mode=='clean_grant' else 0)
    finally:
        h.close()
        t.tearDown()
for mode in ('no_replacement','both','left_only','clock','elapsed','clean_grant','prior_stake','incoming_stake','early','past'):
    result,ok=check(mode)
    print(mode, 'PASS' if ok else 'CHECK' if ok is None else 'FAIL', result)
    if not ok:failed.append(mode)
sys.exit(int(bool(failed)))
