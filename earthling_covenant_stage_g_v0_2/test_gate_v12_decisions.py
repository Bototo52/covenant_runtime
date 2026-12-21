"""Independent proposed acceptance checks for Stage F gate v1.2.
Run python3 -B test_gate_v12_decisions.py /path/to/extracted/earthling_covenant_stage_f_v0_4
Tests use the supplied public round API and the package's builders. Failures identify
differences from the proposed safeguards, including choices still open in gate v1.2.
"""
import sys
from pathlib import Path
from fractions import Fraction as F
from dataclasses import replace
import unittest

if __name__ == '__main__':
    sys.path.insert(0, str(Path(sys.argv.pop(1) if len(sys.argv)>1 else '.').resolve()))

from tests.stage_f_fixtures import (PANEL,VOTES,REVIEWERS,REVIEW_VOTES,NodeRoundInput,
                                    backed,person,commons,evidence,family,got,with_shock,default_claims)
from stage_b.models import NeedClass
from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException

def pair(a=2,b=2,whole=True):
    return {n:(person(n.lower(),q,0,0,whole),) for n,q in [('A',a),('B',b)]}

def triage(stated,verified_b):
    t,x=family(commons(20,verified_b,16),pair(2,verified_b))
    x['A']=NodeRoundInput((person('a',stated,0,0,True),))
    r=t.run_round(1,x)
    a,b=r.award('A','a'),r.award('B','b')
    assert a.entitlement==2 and a.recognized==2 and a.standing_intact
    return a.preservation,b.preservation,a.continuity.value,b.continuity.value

def hold(reissue=False,exception=True):
    # The loss finding, evidence, affected case and supply stay identical.
    t,x=family(commons(21),pair(whole=False))
    first=t.run_round(1,with_shock(x,'root',F(-11,4)))
    case=first.nodes['root'].open_cases[0].case_id
    ex=ContinuityException(loss_prevented=F(6,5),finding='A single expected future loss of 1.2',
        evidence_digest='same-loss',attested_by='lab',independent=True,necessary=True,
        review_votes=(PanelVote('P3',True),PanelVote('P4',True)),review_panel=PANEL)
    result=[]
    for i in (2,3,4):
        if i==2 or reissue:
            try:
                t.issue_panel_order('o'+str(i),case,{('A','a'):F(3,5)},'minimum safeguard',
                                    VOTES,PANEL,i,i if reissue else 4,backed(t,ex,'root') if exception else None)
            except (ValueError,PermissionError):
                if not reissue or i==2: raise
        rep=t.run_round(i,with_shock(x,'root',F(-129,40) if exception else F(-11,4)))
        n=rep.nodes['root']
        assert n.flow.step.opening_stock==21
        result.append((n.delivered_total,n.kept_back))
    return result

def pending(duplicate=False,refused=False):
    names='ABC' if duplicate else 'AB'
    tree,x=family(commons(62),{n:() for n in names})
    for n in names:
        who=n.lower()
        ents=(person(who,0,0,2),)
        duty='same' if n in 'AC' else 'other'
        docs=tuple(replace(c,obligation_id=duty) for c in default_claims(n,ents))
        x[n]=NodeRoundInput(ents,claims=docs)
    if refused:
        auth=tree.topology.nodes['root'].authority
        d=auth.review(('A','a'),NeedClass.DISCRETIONARY,'same',F(2),evidence(2,False),
                      REVIEWERS,REVIEW_VOTES,0,valid_through=9)
        assert d.status.value=='refused'
    r=tree.run_round(1,x)
    return got(r,*names)

class DecisionTests(unittest.TestCase):
    def test_1_original_scarcity(self):
        self.assertEqual(triage(4,2)[:2],(0,2))

    def test_1_known_viable_whole_before_uncertain(self):
        # With 4 available B can be fully preserved. A's 2 is still unconfirmed.
        self.assertEqual(triage(3,4),(0,4,'unmet','met'))

    def test_2_unassigned_amount_is_released(self):
        self.assertEqual(hold(exception=False),[(1,0)]*3)

    def test_3_one_order_stops_before_equality(self):
        self.assertEqual([h for _,h in hold()],[F(2,5),F(2,5),0])

    def test_3_same_loss_across_successive_orders(self):
        events=hold(reissue=True)
        self.assertLess(sum(h for _,h in events),F(6,5),events)

    def test_4_two_distinct_pending_requests(self):
        self.assertEqual(pending(),(1,1))

    def test_4_duplicate_pending_request_across_nodes(self):
        a,b,c=pending(duplicate=True)
        self.assertLessEqual(a+c,1,(a,b,c))
        self.assertGreaterEqual(b,1)

    def test_4_refusal_is_not_pending(self):
        self.assertEqual(pending(refused=True),(0,2))

if __name__=='__main__':
    unittest.main(verbosity=2)
