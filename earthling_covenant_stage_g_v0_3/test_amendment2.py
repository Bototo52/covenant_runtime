"""Proposed regression checks for the two amendments. Run from Stage F with PYTHONPATH=."""
from unittest import TestCase, main
from authority_cases import (base, approve, run, overlap, repeat, duplicate, timing, AMT, CAP,
                             APPEAL_VOTES, APPROVAL_VOTES, MEMBERS, place_order, CUT, exc, outcome)

SAFE=('1/2','1/2','0')
HELD=('1/2','1/10','2/5')

class Controls(TestCase):
    def test_valid_panels(self):
        self.assertEqual(timing("none")[0],HELD)

    def test_existing_order_and_second_panel_overlap_checks(self):
        for actor in ('P1','P3'):
            for role in ('yes','no','conflicted','alternate'):
                self.assertIn(overlap(actor,role),[SAFE,('rejected','PermissionError')])

    def test_attestation_before_approval(self):
        self.assertEqual(timing("before")[0], SAFE)

    def test_new_order_after_review(self):
        self.assertEqual(repeat(True,True)[1][-1],[('B',False)])

    def test_previous_unreviewed_cut_stays_overdue(self):
        self.assertEqual(repeat(False)[1][-1],[('B',True)])

    def test_repeating_identical_evidence_is_idempotent(self):
        self.assertEqual(duplicate('lab'),duplicate(None))

class Amendments(TestCase):
    def check_seat(self,person,role):
        result=overlap(person,role)
        self.assertIn(result, [SAFE,('rejected','PermissionError')])

    def test_registration_panel_extra_yes(self):
        self.check_seat('P7','yes')

    def test_registration_panel_dissent(self):
        self.check_seat('P7','no')

    def test_registration_panel_conflicted(self):
        self.check_seat('P7','conflicted')

    def test_registration_panel_alternate(self):
        self.check_seat('P7','alternate')

    def test_original_attestor_on_approval(self):
        self.check_seat('lab','no')

    def test_affected_claimant_on_approval(self):
        self.check_seat('b','no')

    def test_supplemental_attestor_on_amendment(self):
        self.assertEqual(overlap('attestor','no','amend')[0],'rejected')

    def test_approval_before_attestation(self):
        self.assertEqual(timing("after")[0],SAFE)

    def test_change_of_attestor_with_same_doc_has_a_record(self):
        plain,other=duplicate(None),duplicate('P5')
        if plain[2]!=other[2]:
            self.assertNotEqual(plain[1],other[1])

    def test_repeat_plain_cut_after_review(self):
        self.assertEqual(repeat(True)[1][-1],[('B',False)])

    def test_repeat_cut_unused_exception_after_review(self):
        self.assertEqual(repeat(True,unused=True)[1][-1],[('B',False)])

if __name__=='__main__':
    main(verbosity=2)
