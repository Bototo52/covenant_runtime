"""Independent release checks. Run with PYTHONPATH=. from the extracted v0.8 package.
Four controls and eight regression tests. An ordinary refusal of an invalid order
is acceptable if the next settlement protects ordinary service.
"""
import unittest
from scenarios import (F, NORMAL, HOLD, LOW, APPEAL_VOTES, PANEL, setup, register, place,
                       step, got, documents, amendment, shortened, attestation, scope)

class Controls(unittest.TestCase):
    def test_renewed_evidence_with_id_preserves_balance(self):
        self.assertEqual(documents("registered"),[(HOLD,HOLD),(HOLD,2*HOLD),(0,2*HOLD)])

    def test_automatic_binding_of_known_doc(self):
        self.assertEqual(documents("known"),documents("registered"))

    def test_round_three_amendment_affects_round_three(self):
        self.assertEqual(amendment("control"),(HOLD,0,HOLD))
        self.assertEqual(amendment("current"),(HOLD,HOLD,2*HOLD))

    def test_valid_independent_attestation(self):
        self.assertEqual(attestation(True,'lab'),('accepted',('d1','d2'),HOLD))
        self.assertEqual(attestation(False,'lab'),('accepted',('d1','d2'),0))

class Register(unittest.TestCase):
    def check_third_document(self, lid):
        t,x,first=setup()
        register(t)
        for r in (2,3):
            place(t,first,r,doc=f'd{r-1}')
            self.assertEqual(step(t,x,r).nodes['root'].kept_back,HOLD)
        try:
            place(t,first,4,lid,doc='d3')
        except (ValueError,PermissionError):
            pass
        result=step(t,x,4)
        self.assertEqual((result.nodes['root'].kept_back,t.loss_usage('winter')),(0,2*HOLD))
        self.assertEqual(got(result,'A','B'),(F(1,2),F(1,2)))

    def test_new_document_missing_id(self):
        self.check_third_document(None)

    def test_new_document_unknown_id(self):
        self.check_third_document('not-registered')

    def test_first_registration_cannot_renew_identical_evidence(self):
        t,x,first=setup()
        total=F(0)
        for r in (2,3,4):
            if r==4:
                register(t,start=r)
            try:
                place(t,first,r,None,doc='d1')
            except (PermissionError,ValueError):
                pass
            total+=step(t,x,r).nodes['root'].kept_back
        self.assertLess(total,NORMAL)
        self.assertEqual(t.loss_usage('winter'), total)

    def test_future_ceiling_not_spendable_now(self):
        t,x,first=setup()
        register(t,cap=LOW)
        place(t,first,cap=LOW,last=5)
        self.assertEqual(step(t,x,2).nodes['root'].kept_back,HOLD)
        try:
            t.amend_loss_ceiling('winter',NORMAL,'future change',APPEAL_VOTES,PANEL,round_num=5)
        except (ValueError,PermissionError):
            pass
        self.assertEqual(step(t,x,3).nodes['root'].kept_back,0)
        self.assertEqual(t.loss_usage('winter'),HOLD)

    def test_shortened_authority_stops_existing_order(self):
        self.assertEqual(shortened(),(3,0,2*HOLD))

    def test_root_order_needs_separate_B_approval(self):
        ordinary=scope(False)
        self.assertEqual(ordinary,((F(1,2),F(1,2)),0))
        t,x,first=setup()
        register(t,scope='A')
        try:
            place(t,first,terms={'A':F(1,2),'B':F(1,10)})
        except (PermissionError, ValueError):
            pass
        rep=step(t,x,2)
        self.assertEqual((got(rep,'A','B'),t.loss_usage("winter")),ordinary)

    def check_rejected_evidence(self,attester,doc):
        direct=attestation(False,attester,doc)
        self.assertIn(direct[0],('PermissionError','ValueError'))
        self.assertEqual(direct[1:],(('d1',),0))
        self.assertEqual(attestation(True,attester,doc)[1:],direct[1:])

    def test_attester_cannot_vote_on_own_evidence(self):
        self.check_rejected_evidence('P3','d2')

    def test_order_cannot_add_empty_evidence(self):
        self.check_rejected_evidence('lab','')

if __name__=='__main__':
    unittest.main(verbosity=2)
