"""Run python3 -B obligation.py PATH_TO_RC4_ROOT using the shipped test helpers."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import (StageGHost,HolonTree,Holon,commons,NodeRoundInput,
    _ent,_ev,_vp,_pv,F,NeedClass,SharedClaim)
def mk():
    return HolonTree(Holon('root',(Holon('sub'),),commons(100,flow=10)))
def check(duty,grant):
    with tempfile.TemporaryDirectory() as td:
        def op():
            return StageGHost.open(mk,Path(td)/'h.db',Path(td)/'cp.json',('J1','J2'),('E1','E2'),
                emergency_roster=('M1','M2'),emergency_cap_fraction=F(1,2))
        h=op()
        try:
            p=NeedClass.PRESERVATION
            for ob,x,y in [('A','R1','R2'),('B','R3','R4')]:
                h.review_recognition('root',('sub','alice'),p,ob,F(2),_ev(F(2),attested_by='lab'+ob),[_vp(x),_vp(y)],_pv(x,y),0)
            def settle(i,ts,ob):
                inputs={'sub':NodeRoundInput((_ent('alice',2),),claims=(SharedClaim('file'+ob,'alice','alice',p,ob,F(2)),),
                        sponsors={'alice':'R1'} if i==1 else {})}
                return h.run_round(i,inputs,transaction_id=f'r{i}',as_of_ts=ts).nodes['sub'].awards['alice'].preservation
            settle(1,10,'A')
            h.advance_clock(82)
            if grant:
                g=h.authorize_emergency_preservation('sg07_case:recognition:preservation:A',
                    _pv('M1','M2'),interval_round=2,as_of_ts=83)
            paid=settle(2,84,duty)
            h.close()
            h=op()
            saved=h.independence_status()['grants'][g.grant_id] if grant else None
            print('filed',duty,'grant',saved.obligation_id if saved else None,'paid',paid,
                  'status',saved.status if saved else None,'used_in_round',saved.used_in_round if saved else None)
            if not grant:return paid==(2 if duty=='B' else 0)
            return (paid==1 and saved.status=='used') if duty=='A' else (paid==2 and saved.status=='expired_unused' and saved.used_in_round is None)
        finally:
            h.close()
checks=[check(d,g) for d in ('A','B') for g in (False,True)]
sys.exit(int(not all(checks)))
