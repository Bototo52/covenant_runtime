"""Two separate invocations in an empty directory. First use the RC1 root, then RC2."""
from pathlib import Path
from tests.test_stage_g_sg08 import _pilot_tree, _pilot_inputs, host_recognize, StageGHost
db=Path("db")
create=not db.exists()
h=StageGHost.open(_pilot_tree,db,Path("cp"),("J1","J2","J3"))
try:
    if create:
        host_recognize(h,_pilot_inputs())
        h.run_round(1,_pilot_inputs())
    print("created" if create else "opened", h.store.sg08_schema_version(),h.verify_host())
finally:
    h.close()
