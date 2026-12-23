"""Independent v0.5 decision probes. Run python3 -B test_v05_followup.py /path/to/extracted/package
Use the directory containing stage_f. Assertions express proposed regression requirements.
"""
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import sys
import unittest

if __name__ == '__main__':
    sys.path.insert(0, str(Path(sys.argv.pop(1) if len(sys.argv)>1 else '.').resolve()))

from tests.stage_f_fixtures import (PANEL,VOTES,REVIEWERS,REVIEW_VOTES,NodeRoundInput,
                                    backed,person,commons,evidence,family,got,with_shock,default_claims)
from stage_b.models import NeedClass
from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException

def triage(b_whole, use_order):
    people={'A':(person('a',2,0,0,True),),'B':(person('b',2,0,0,b_whole),)}
    t,x=family(commons(22),people)
    x['A']=NodeRoundInput((person('a',4,0,0,True),))
    r=t.run_round(1,with_shock(x,'root',F(-7,4)))
    if use_order:
        assert got(r,'A','B')==(0,2) and t.state.nodes['root'].commons.stock==22
        case=r.nodes['root'].open_cases[0].case_id
        try:
            t.issue_panel_order('plain',case,{('A','a'):F(2)},'ordinary division',VOTES,PANEL,2,2)
        except (ValueError, PermissionError):
            pass
        r=t.run_round(2,x)
    a,b=r.award('A','a'),r.award('B','b')
    assert a.entitlement==a.recognized==2 and a.standing_intact
    return a.preservation,b.preservation,a.continuity.value,b.continuity.value

def concurrent_loss(same):
    # Two equal local stocks with independent shortages. All quantities are in the same units.
    people={i:(person(i.lower(),2,0,0),) for i in 'AB'}
    t,x=family(commons(100),people,{i:commons(21) for i in people})
    r=t.run_round(1,with_shock(with_shock(x,'A',F(-11,4)),'B',F(-11,4)))
    assert got(r,'A','B')==(1,1)
    for n in people:
        case=r.nodes[n].open_cases[0].case_id
        key='common' if same else n
        ex=ContinuityException(loss_prevented=F(7,10),finding='single threatened loss '+key,
            evidence_digest=key,attested_by='lab',independent=True,necessary=True,
            review_votes=(PanelVote('P3',True),PanelVote('P4',True)),review_panel=PANEL)
        try:
            t.issue_panel_order('o'+n,case,{(n,n.lower()):F(3,5)},'protect '+key,VOTES,PANEL,2,2,backed(t,ex,n))
        except (ValueError,PermissionError):
            if not same or n=='A': raise
    rep=t.run_round(2,x)
    assert t.run_round(2,x) is rep
    held=tuple(rep.nodes[n].kept_back for n in 'AB')
    assert sum(held)+sum(got(rep,'A','B'))==2
    return held

def surplus(blocked=False,duplicate=False,refuse=False):
    names='ABC' if duplicate else 'AB'
    t,x=family(commons(62),{n:() for n in names},{'C':commons(20)} if blocked else None)
    for n in names:
        ents=(person(n.lower(),0,0,2),)
        docs=tuple(replace(d,obligation_id='same' if n in 'AC' else 'other') for d in default_claims(n,ents))
        x[n]=NodeRoundInput(ents,claims=docs)
    if refuse:
        d=t.topology.nodes['root'].authority.review(('A','a'),NeedClass.DISCRETIONARY,'same',F(2),
            evidence(2,False),REVIEWERS,REVIEW_VOTES,0,valid_through=1)
        assert d.status.value=='refused'
    r=t.run_round(1,with_shock(x,'root',F(-11,2)))
    if refuse:
        assert got(r,'A','B')==(0,2) and t.state.nodes['root'].commons.stock==62
        r=t.run_round(2,x)
    return got(r,*names)

class Followup(unittest.TestCase):
    def test_01_verified_whole_control(self):
        self.assertEqual(triage(True,False),(0,2,'unmet','met'))

    def test_02_verified_divisible_before_uncertain_whole(self):
        self.assertEqual(triage(False,False),(0,2,'unmet','met'))

    def test_03_plain_order_cannot_invert_continuity_priority(self):
        self.assertEqual(triage(True,True),(0,2,'unmet','met'))

    def test_04_two_distinct_losses_control(self):
        self.assertEqual(concurrent_loss(False),(F(2,5),F(2,5)))

    def test_05_one_loss_budget_for_the_tree(self):
        held=concurrent_loss(True)
        self.assertLess(sum(held),F(7,10),held)

    def test_06_duplicate_control(self):
        a,b,c=surplus(duplicate=True)
        self.assertEqual((a+c,b),(1,1))

    def test_07_duplicate_with_no_local_capacity_cannot_block_valid_route(self):
        self.assertEqual(surplus(blocked=True,duplicate=True),(1,1,0))

    def test_08_expired_refusal_without_new_review(self):
        self.assertEqual(surplus(refuse=True),(0,2))

if __name__=='__main__':
    unittest.main(verbosity=2)
