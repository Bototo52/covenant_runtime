"""Run with Python -B from outside each package. See README."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tests.stage_f_fixtures import recognize,commons
from stage_f.coupling import HolonTree
from stage_f.holon import Holon,NodeRoundInput
from stage_b.models import EntityRoundInput
from stage_g.host import StageGHost
from fractions import Fraction as F
def mk():
    return HolonTree(Holon("root",(Holon("sub"),),commons(100,flow=10)))
def op():
    return StageGHost.open(mk,Path('state.db'),Path('cp.json'),('J1','J2'),('EXT1','EXT2'))
inp={'sub':NodeRoundInput((EntityRoundInput("alice","alice",F(1),F(0),()),))}
h=op()
if sys.argv[2]=='create':
    recognize(h.tree,inp)
    h.persist_recognition()
    print('original',h.run_round(1,inp,transaction_id="r1").nodes["sub"].awards["alice"].preservation)
else:
    def facts():
        state=h.independence_status()
        return (state["schema_version"],len(state['open_cases']),[r.provenance_status for r in state["records"].values()])
    a=facts()
    print('migrated',a)
    h.close()
    h=op()
    assert a==facts() and a[1] and set(a[2])=={'legacy_unverified'}
    print('reboot',facts())
    print('next award',h.run_round(2,inp,transaction_id="r2",as_of_ts=1).nodes["sub"].awards["alice"].preservation)
h.close()
