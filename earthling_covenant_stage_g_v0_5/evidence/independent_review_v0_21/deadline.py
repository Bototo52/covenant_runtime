"""Run the same decisions in the two unmodified releases."""
import sys
from tests.stage_f_v021_fixtures import Scene, OUTSIDE, CaseKind, got
from stage_f.ledger import MODEL_VERSION
print(MODEL_VERSION)
for orders in [('hold-a','root-holds-c'),('hold-a','mid-moves','root-holds-c')]:
    for closing in ('none','transfer','hold','both'):
        checks=[]
        if closing in ('transfer','both'): checks.append((2,'A',CaseKind.REALLOCATION_CUT,OUTSIDE))
        if closing in ('hold','both'): checks.append((2,'root',CaseKind.WITHHELD,OUTSIDE))
        s=Scene(*orders,rounds=4,last=5,reviews=checks)
        print(orders,closing,[(r,list(map(str,got(rep,*'ABC'))),[n.panel_order_applied for n in rep.nodes.values() if n.panel_order_applied]) for r,rep in s.reports.items()], 'charges',s.tree.loss_usage('L'),s.tree.loss_usage('M'))
