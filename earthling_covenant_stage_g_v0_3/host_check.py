"""Live Stage F host tests. Use the original distribution on PYTHONPATH with assertions enabled."""
from fractions import Fraction as F
from tests.test_stage_f_interactions import steady,exception,order
from tests.stage_f_fixtures import (person, family, commons, NodeRoundInput, got, FRESH_VOTES,
                                    PANEL, backed, review_cuts)
from stage_f.holon import SHORTAGES
from stage_f.ledger import MODEL_VERSION
import csv,json,collections
def run(rootcut,cap=F(1),which='rb',child=F(3,4),move=F(1,2),ordinary=False):
    people={'A':(person('a',move,0,0,True),),'B':(person('b',2,0,0),),'C':(person('c',F(1,2),0,0),)}
    t,x=family(commons(22),people,{'B':commons(F(43,2))})
    x['A']=NodeRoundInput((person('a',1,0,0,True),))
    r=t.run_round(1,steady(t,x,1,'root','B'))
    auto=got(r,*'ABC')
    assert auto==(0,F(3,2),F(1,2))
    if 'r' in which:
        order(t,r,'root',{'A':move,'B':F(3,2)-rootcut,'C':rootcut-F(1,4)},None if ordinary else exception(cap))
    if 'b' in which:
        case=next(c.case_id for c in r.nodes['B'].open_cases if c.kind in SHORTAGES)
        t.issue_panel_order('order-B',case,{('B','b'):F(3,2)-child},'continuity in B',
                            FRESH_VOTES,PANEL,2,2,backed(t,exception(cap),'B'))
    r=t.run_round(2,x)
    paid=got(r,*'ABC')
    assert not t.problems(t.checkpoint())
    fields='awards gaps continuity preservation_transfers reallocation_cuts displaced causal_review'.split()
    ledger={}
    for n in ('root','A','B','C'):
        y=r.nodes[n];p=y.record.payload
        ledger[n]={k:p[k] for k in fields}
        ledger[n].update(applied=y.panel_order_applied,aside=y.panel_order_set_aside,exception_used=p['commons']['exception_used'])
    det=[z for p in ledger.values() for v in p['causal_review'] for z in v['determination']]
    moved=sum((a for p in ledger.values() for _,k,_,a in p['preservation_transfers'] if k[0]=='B'),F())
    traced=any(z['claimant'][0]=='B' and z['disposition']=='transferred' and z['amount']==moved for z in det)
    charged=t.loss_usage('winter') if 'winter' in t.losses else F()
    assert charged<cap
    out=dict(root_B_cut=rootcut,child_B_cut=child,A_request=move,ceiling=cap,orders=which,ordinary_root=ordinary,
             applied=' '.join(n for n,p in ledger.items() if p['applied']),A=paid[0],B=paid[1],C=paid[2],
             verified_drop=2-sum(paid[1:]),withheld=2-sum(paid),counted=charged,
             B_transferred=moved,B_transfer_without_determination=int(bool(moved and not traced)))
    if out['B_transfer_without_determination']:
        assert out['applied']=='root B'
        for n in ('root','B'):
            assert {'P1','P2','P9','P10'}<=set(ledger[n]['causal_review'][0]['review_exclusions'])
    return out,ledger,t
