"""A15 extension. Verify award and durable grant agree on the recipient."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import (StageGHost,HolonTree,Holon,commons,NodeRoundInput,
    _ent,_ev,_vp,_pv,F,NeedClass,SharedClaim)
def mk():
    return HolonTree(Holon("root",(Holon("sub"),),commons(100,flow=10)))
def check(sponsor):
    with tempfile.TemporaryDirectory() as td:
        def op():
            return StageGHost.open(mk,Path(td)/'h.db',Path(td)/'cp.json',('J1','J2'),('E1','E2'),
                emergency_roster=('M1','M2'),emergency_cap_fraction=F(1,2))
        h=op()
        try:
            p=NeedClass.PRESERVATION
            for method,name,n,x,y,r in [(h.review_recognition,'alice',2,'R1','R2',0),
                    (h.review_recognition,'bob',3,'R3','R4',0),(h.appeal_recognition,'bob',3,'T1','T2',1)]:
                method('root',('sub',name),p,'duty-1',F(n),_ev(F(n)),[_vp(x),_vp(y)],_pv(x,y),r)
            def settle(i,ts,who):
                inputs={'sub':NodeRoundInput((_ent('alice',2),_ent('bob',3)),claims=(
                    SharedClaim('d_a','alice','alice',p,'duty-1',F(2)),
                    SharedClaim('d_b','bob','bob',p,'duty-1',F(3))),
                    sponsors={'bob':who} if who else {})}
                rep=h.run_round(i,inputs,transaction_id=f'r{i}',as_of_ts=ts)
                return {k:str(v.preservation) for k,v in rep.nodes['sub'].awards.items()}
            interim=settle(1,10,sponsor)
            h.advance_clock(82)
            g=h.authorize_emergency_preservation('sg07_case:recognition:preservation:duty-1',
                _pv('M1','M2'),interval_round=2,as_of_ts=83)
            h.close()
            h=op()
            paid=settle(2,84,None)
            h.close()
            h=op()
            saved=h.independence_status()['grants'][g.grant_id]
            print(sponsor,interim,'grant',saved.claimant,saved.cap_amount,'paid',paid,saved.status)
            return all(F(v)==0 or k==saved.claimant[1] for k,v in paid.items())
        finally:
            h.close()
results=[check(x) for x in ('T1','lab')]
sys.exit(int(not all(results)))
