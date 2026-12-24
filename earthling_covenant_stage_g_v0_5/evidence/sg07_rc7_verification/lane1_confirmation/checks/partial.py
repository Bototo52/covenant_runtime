"""Ordinary-first allocation with unequal emergency grants, restart and replay."""
from pathlib import Path
import sys,tempfile
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import (StageGHost,HolonTree,Holon,commons,NodeRoundInput,
    _ent,_ev,_vp,_pv,F,NeedClass,SharedClaim)
def check(flow,reverse,ordinary):
    with tempfile.TemporaryDirectory() as td:
        def mk():return HolonTree(Holon('root',(Holon('sub'),),commons(100,flow=F(flow))))
        def op():return StageGHost.open(mk,Path(td)/'h.db',Path(td)/'cp.json',('J1','J2'),('E1','E2'),
                emergency_roster=('M1','M2'),emergency_cap_fraction=F(1,2))
        h=op()
        try:
            p=NeedClass.PRESERVATION
            order='CBA' if reverse else 'ABC'
            a={'A':2,'B':2,'C':4}
            for ob in order:
                x,y=('R1' if ob!='B' else 'R2'),ob+'3'
                h.review_recognition('root',('sub','alice'),p,ob,F(a[ob]),_ev(F(a[ob]),attested_by='lab'+ob),
                    [_vp(x),_vp(y)],_pv(x,y),0)
            def settle(i,ts,obs):
                claims=tuple(SharedClaim('doc'+ob,'alice','alice',p,ob,F(a[ob])) for ob in obs)
                inputs={'sub':NodeRoundInput((_ent('alice',sum(a[k] for k in obs)),),claims=claims,
                        sponsors={'alice':'R1'} if i==1 else {})}
                return h.run_round(i,inputs,transaction_id=f'r{i}',as_of_ts=ts).nodes['sub'].awards['alice'].preservation
            settle(1,10,'A')
            h.advance_clock(82)
            for ob in order.replace('B',''):
                h.authorize_emergency_preservation('sg07_case:recognition:preservation:'+ob,
                    _pv('M1','M2'),interval_round=2,as_of_ts=83)
            obs=order if ordinary else order.replace('B','')
            paid=settle(2,84,obs)
            h.close()
            h=op()
            assert settle(2,84,obs)==paid and h.verify_host()==[]
            saved={g.obligation_id:g for g in h.independence_status()['grants'].values()}
            recorded=[F(saved[o].attributed_amount) for o in 'AC']
            extra=max(F(0),paid-(2 if ordinary else 0))
            print('flow',flow,'filed',obs,'paid',paid,'attributed A C',*recorded)
            assert paid==min(flow,5 if ordinary else 3)
            assert recorded==[extra/3,2*extra/3]
            assert all(g.status==('used' if extra else 'expired_unused') for g in saved.values())
        finally:h.close()
for flow in range(1,6):
    for rev in (False,True):
        for ordinary in (False,True):check(flow,rev,ordinary)
