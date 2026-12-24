from pathlib import Path
import sys,tempfile
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.test_stage_g_sg07 import StageGHost,HolonTree,Holon,commons,NodeRoundInput,_ent,_ev,_vp,_pv,F,NeedClass
def mk(label):
    return HolonTree(Holon('root',(Holon(label,(Holon('sub'),),commons(100,flow=10)),),commons(100,flow=10)))
def compare(left,root,label,clock):
    with tempfile.TemporaryDirectory() as td:
        def op():
            return StageGHost.open(lambda:mk(label),Path(td)/'h.db',Path(td)/'cp.json',('J1','J2'),('E1','E2'),emergency_roster=('M1','M2'),emergency_cap_fraction=F(1,2))
        h=op()
        try:
            for n,a in [(label,left),('root',root)]:
                h.review_recognition(n,('sub','alice'),NeedClass.PRESERVATION,'sub/alice:preservation',F(a),_ev(F(a)),[_vp('R1'),_vp('R2')],_pv('R1','R2'),0)
            def pay(i,ts):
                inputs={'sub':NodeRoundInput((_ent('alice',4),),sponsors={'alice':'R1'} if i==2 else {})}
                return h.run_round(i,inputs,transaction_id=f'r{i}',as_of_ts=ts).nodes['sub'].awards['alice'].preservation
            base=pay(1,0)
            interim=pay(2,10)
            if clock=='elapsed':
                h.advance_clock(82)
                r,ts=3,83
            else:
                pay(3,13)
                assert pay(4,14)==0
                r,ts=5,15
            g=h.authorize_emergency_preservation('sg07_case:recognition:preservation:sub/alice:preservation',_pv('M1','M2'),interval_round=r,as_of_ts=ts)
            h.close()
            h=op()
            actual=pay(r,ts+1)
            print(clock,'node',label,'amount',left,'root',root,'base',base,'interim',interim,'cap',g.cap_amount,'paid',actual,'expected',base/2)
            return actual==base/2
        finally:
            h.close()
checks=[compare(*pair,label,clock) for label in ('left','west') for clock in ('elapsed','round') for pair in [(2,2),(2,4),(4,2),(4,4)]]
sys.exit(int(not all(checks)))
