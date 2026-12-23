"""Acceptance on committed journal data, without consulting the routing helper."""
from collections import Counter
from fractions import Fraction as F
import csv,json,sys,unittest
from host_check import run,review_cuts

def inspect(ledger):
    transfers=Counter()
    holds=Counter()
    findings=set()
    for p in ledger.values():
        for _,k,_,amt in p['preservation_transfers']:
            transfers[tuple(k)]+=amt
        for case in p['causal_review']:
            for x in case['determination']:
                findings.add((tuple(x['claimant']),x['disposition'],x['amount']))
    missing=[]
    for k,amt in sorted(transfers.items()):
        if amt>0 and (k,'transferred',amt) not in findings:
            missing.append((k,'transferred',str(amt)))
        auto={'A':F(0),'B':F(3,2),'C':F(1,2)}[k[0]]
        paid=next(a[1] for a in ledger[k[0]]['awards'] if a[0]==k[1])
        held=auto-paid-amt
        if held>0 and (k,'withheld',held) not in findings:
            missing.append((k,'withheld',str(held)))
    return missing

class Acceptance(unittest.TestCase):
    def test_missing_transfer(self):
        row,p,t=run(F(3,8))
        self.assertEqual((row['counted'],row['B_transferred']),(F(19,24),F(1,3)))
        self.assertFalse(inspect(p))
        review_cuts(t)
        self.assertFalse(t.problems(t.checkpoint()))
    def test_already_routed(self):
        row,p,t=run(F(1,2))
        self.assertEqual(row['B_transferred'],F(3,8))
        self.assertFalse(inspect(p))
        for n in ('root','B'):
            self.assertTrue({'P1','P2','P9','P10'}<=set(p[n]['causal_review'][0]['review_exclusions']))
    def test_short_finding_cannot_pass(self):
        _,p,_=run(F(1,2))
        for z in p['root']['causal_review'][0]['determination']:
            if z['claimant'][0]=='B' and z['disposition']=='transferred':
                z['amount']=F(1,8)
        self.assertEqual(inspect(p),[(('B','b'),'transferred','3/8')])
    def test_grid(self):
        failures=[]
        for cut in range(2,7):
            for child in range(cut,9):
                for move in (2,4,6):
                    for cap in (7,8,9,10):
                        row,p,t=run(F(cut,8),F(cap,8),child=F(child,8),move=F(move,8))
                        if inspect(p):
                            failures.append((cut,child,move,cap,inspect(p)))
        self.assertEqual(len(failures),0,repr(failures[:3]))
if __name__=='__main__': unittest.main(verbosity=2)
