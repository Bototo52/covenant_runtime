"""Matched rounds with identical decision histories and round-three shocks set to zero."""
import sys, tests
from pathlib import Path
tests.__path__.append(str(Path(sys.argv[1]).resolve()/'tests'))
from tests.stage_f_v021_fixtures import Scene,OUTSIDE,CaseKind,got
from stage_f.ledger import MODEL_VERSION
import stage_f.coupling as coupling
assert Path(coupling.__file__).resolve().parent.parent==Path.cwd().resolve()
for review in (False,True):
    s=Scene('hold-a','mid-moves','root-holds-c',last=5)
    print(MODEL_VERSION, 'second-round transfer reviewed',review)
    if review:
        s.tree.complete_review(s.case('A',CaseKind.REALLOCATION_CUT).case_id,'reviewed',OUTSIDE,{v.member_id for v in OUTSIDE})
    for r,rep in ((2,s.report),(3,s.tree.run_round(3,s.x))):
        print('round',r,'awards',tuple(map(str,got(rep,*'ABC'))),'applied',
              [n.panel_order_applied for n in rep.nodes.values() if n.panel_order_applied])
        if r==3:
            print('opening stocks and shocks', [(n,str(node.flow.step.opening_stock),str(s.x[n].shock) if n in s.x else '0') for n,node in rep.nodes.items()])
            print('reasons',[(n,node.panel_order_set_aside) for n,node in rep.nodes.items() if node.panel_order_set_aside])
            print('transfers', [entry for node in rep.nodes.values() for entry in node.record.payload['preservation_transfers']])
            print('loss balances',*(s.tree.loss_usage(loss) for loss in 'LM'))
