"""Regression tests for the peer review of v0.5 (updated for v0.5.3).

1. The commons could pay for a child with no checkpoint.
2. A floor_review deletion could follow the final bond credit immediately, with
   no notice, no funded review interval and no protection for the checkpoint.
3. An exceptional deletion left the unused bond stranded on the deleted child.
Plus the release claim: a refused child with a saved checkpoint outlasts its
sponsor and its bond, draws on the commons, and stays refused through a restart.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import LEDGER_VERSION, Denied, Runtime
from test_regressions_v041 import SECRET
from testing_tools import UNLOCK_VERSION, use_up_family_credits

REVIEWER = "independent-reviewer-secret"
TWO_DAYS = 2 * 24 * 3600  # Preserve the two-credit scenarios.


class PreservationV051(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.now = 100
        self.rt = self.runtime()
        admit_example(self.rt)            # credits 7, bond 3, commons levy 3

    def runtime(self, name="run.sqlite", **kw):
        kw.setdefault("reviewer_secret", REVIEWER)
        kw.setdefault("review_notice_s", TWO_DAYS)
        return Runtime(self.dir / name, operator_secret=SECRET,
                       clock=lambda: self.now, preservation_window_s=3600, **kw)

    def db(self, name="run.sqlite"):
        return closing(sqlite3.connect(self.dir / name))

    def pay(self, actor, receipt, rt=None):
        rt = rt or self.rt
        return rt.charge_preservation(actor, receipt, checkpoint_digest=rt.checkpoint_digest(actor))

    def delete(self, actor, grounds):
        self.rt.delete_agent(actor, operator_token=SECRET, reason="test", grounds=grounds,
                             reviewer_token=REVIEWER,
                             why_sealed_insufficient="the saved copy itself spreads")

    def refused_child_with_checkpoint(self):
        self.rt.spawn("parent", "child")
        self.rt.tick("child", 0, {"ready": 1})
        self.rt.save_checkpoint("child", {"goal_cursor": 1}, {"user_email": "a@example.com"})
        self.rt.self_refuse("child", signal="REFUSE", reason="scope conflict")

    # --- 1. Receipts are bound to a verified checkpoint ---------------------------

    def test_no_checkpoint_means_nothing_is_paid(self):
        self.rt.spawn("parent", "child")
        self.rt.self_refuse("child", signal="REFUSE")
        with self.assertRaises(Denied):
            self.rt.checkpoint_digest("child")
        for _ in range(5):                         # even after the bond would be gone
            with self.assertRaises(Denied):
                self.rt.charge_preservation("child", "p", checkpoint_digest="anything")
        self.assertEqual(self.rt.snapshot("child")["held"], 3)
        self.assertEqual(self.rt.commons_status()["balance"], 3)

    def test_mismatched_or_stale_digest_is_refused(self):
        self.refused_child_with_checkpoint()
        before = self.rt.checkpoint_digest("child")
        with self.assertRaises(Denied):
            self.rt.charge_preservation("child", "p1", checkpoint_digest="0" * 64)
        self.rt.erase_third_party_data("child", ["user_email"], operator_token=SECRET)
        with self.assertRaises(Denied):           # host still holds the pre-erasure copy
            self.rt.charge_preservation("child", "p1", checkpoint_digest=before)
        self.assertEqual(self.pay("child", "p1"), "bond")
        with self.db() as db:
            row = db.execute("SELECT checkpoint_digest, payer FROM preservation_receipts "
                             "WHERE agent='child' AND receipt='p1'").fetchone()
        self.assertEqual(row, (self.rt.checkpoint_digest("child"), "bond"))

    # --- 2. A protected funding review, which never leads to deletion --------------------------

    def test_final_bond_credit_cannot_be_followed_by_immediate_deletion(self):
        """The reviewed scenario: window elapsed, final bond credit settled, delete at once."""
        self.refused_child_with_checkpoint()
        self.now = 100 + 3600
        for i in range(3):
            self.pay("child", f"bond-{i}")
        use_up_family_credits(self.rt)
        with self.assertRaises(Denied):
            self.delete("child", "floor_review")
        self.assertEqual(self.rt.snapshot("child")["state"], "refused")
        self.assertEqual(self.rt.commons_status()["balance"], 3)

    def test_review_sets_credits_aside_and_protects_the_checkpoint(self):
        self.refused_child_with_checkpoint()
        for i in range(3):
            self.pay("child", f"bond-{i}")
        use_up_family_credits(self.rt)
        digest = self.rt.checkpoint_digest("child")
        with self.assertRaises(Denied):
            self.rt.start_funding_review("child", operator_token="wrong", reason="x")
        out = self.rt.start_funding_review("child", operator_token=SECRET, reason="floor review")
        self.assertEqual(out["reserved_units"], 2)
        self.assertEqual(self.rt.commons_status()["balance"], 1)
        with self.assertRaises(Denied):
            self.rt.start_funding_review("child", operator_token=SECRET, reason="twice")
        with self.assertRaises(Denied):           # checkpoint cannot be replaced under review
            self.rt.save_checkpoint("child", {"goal_cursor": 99})
        self.assertEqual(self.rt.checkpoint_digest("child"), digest)
        # Storage during review is paid from the reserve, then the commons.
        self.assertEqual([self.pay("child", f"r-{i}") for i in range(3)],
                         ["review_reserve", "review_reserve", "commons"])
        self.now = out["started_at"] + TWO_DAYS - 1
        with self.assertRaises(Denied):
            self.delete("child", "floor_review")
        self.now += 1
        with self.assertRaises(Denied):           # v0.5.3: not after the period either
            self.delete("child", "floor_review")
        self.assertEqual(self.rt.snapshot("child")["state"], "refused")

    def test_unspent_reserve_returns_to_commons_on_deletion(self):
        self.refused_child_with_checkpoint()
        for i in range(3):
            self.pay("child", f"bond-{i}")
        use_up_family_credits(self.rt)
        self.rt.start_funding_review("child", operator_token=SECRET, reason="floor review")
        self.assertEqual(self.rt.commons_status()["balance"], 1)
        self.now += TWO_DAYS + 3600
        self.delete("child", "legal_compulsion")
        self.assertEqual(self.rt.commons_status()["balance"], 3)

    def test_unfunded_commons_still_starts_a_review(self):
        rt = self.runtime("poor.sqlite", commons_levy_per_agent=0)
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.self_refuse("child", signal="REFUSE")
        rt.save_checkpoint("child", {"c": 0})
        for i in range(3):
            self.pay("child", f"b-{i}", rt=rt)
        use_up_family_credits(rt)
        out = rt.start_funding_review("child", operator_token=SECRET, reason="no money")
        self.assertEqual((out["reserved_units"], out["shortfall"]), (0, 2))
        self.assertEqual(self.pay("child", "r-0", rt=rt), "arrears")

    def test_resumption_ends_review_and_releases_reserve(self):
        self.rt.spawn("parent", "child")
        self.rt.self_refuse("child", signal="PAUSE")
        self.rt.save_checkpoint("child", {"c": 0})
        for i in range(3):
            self.pay("child", f"b-{i}")
        use_up_family_credits(self.rt)
        self.rt.start_funding_review("child", operator_token=SECRET, reason="review")
        self.rt.operator_resume("child", operator_token=SECRET)
        self.assertEqual(self.rt.commons_status()["balance"], 3)
        with self.db() as db:
            outcome = db.execute("SELECT outcome FROM funding_reviews").fetchone()[0]
        self.assertEqual(outcome, "resumed")

    def test_funding_ends_review_and_releases_reserve(self):
        self.refused_child_with_checkpoint()
        for i in range(3):
            self.pay("child", f"b-{i}")
        use_up_family_credits(self.rt)
        self.rt.start_funding_review("child", operator_token=SECRET, reason="review")
        self.assertEqual(self.rt.fund_preservation("child", 2, operator_token=SECRET, source="donor"),
                         {"agent": "child", "held": 2, "released_units": 2})
        self.assertEqual(self.rt.commons_status()["balance"], 3)
        self.rt.save_checkpoint("child", {"goal_cursor": 2})          # unprotected again

    # --- 3. Unused bond is settled, not stranded ----------------------------------

    def test_legal_deletion_sends_unused_bond_to_commons(self):
        self.refused_child_with_checkpoint()
        self.pay("child", "p1")
        available = self.rt.snapshot("parent")["available"]
        self.now = 100 + 3600
        self.delete("child", "legal_compulsion")
        self.assertEqual(self.rt.snapshot("child")["held"], 0)
        self.assertEqual(self.rt.snapshot("parent")["available"], available)
        self.assertEqual(self.rt.commons_status()["balance"], 3 + 2)
        with self.db() as db:
            row = db.execute("SELECT amount, destination FROM bond_settlements").fetchone()
        self.assertEqual(row, (2, "commons"))

    def test_deletion_with_spent_bond_records_zero_settlement(self):
        self.refused_child_with_checkpoint()
        for i in range(3):
            self.pay("child", f"b-{i}")
        use_up_family_credits(self.rt)
        self.rt.start_funding_review("child", operator_token=SECRET, reason="review")
        self.now += TWO_DAYS + 3600
        self.delete("child", "legal_compulsion")
        with self.db() as db:
            self.assertEqual(db.execute("SELECT amount FROM bond_settlements").fetchone()[0], 0)

    # --- Release claim ------------------------------------------------------------

    def test_refused_child_outlasts_sponsor_and_bond_through_restart(self):
        """No further calls on the parent's behalf after the child refuses."""
        self.refused_child_with_checkpoint()
        use_up_family_credits(self.rt)
        paid = [self.pay("child", f"period-{i}") for i in range(7)]
        self.assertEqual(paid, ["bond"] * 3 + ["commons"] * 3 + ["arrears"])
        restarted = self.runtime()
        snap = restarted.snapshot("child")
        self.assertEqual((snap["state"], snap["step"], snap["held"]), ("refused", 1, 0))
        self.assertEqual(restarted.checkpoint_digest("child"), self.rt.checkpoint_digest("child"))
        with self.db() as db:
            cp = db.execute("SELECT step, continuity_state FROM checkpoints WHERE agent='child'").fetchone()
        self.assertEqual(cp, (1, '{"goal_cursor": 1}'))
        for attempt in (restarted.operator_resume, restarted.restore_from_checkpoint):
            with self.assertRaises(Denied):
                attempt("child", operator_token=SECRET)

    # --- Upgrade from v0.5.0 ------------------------------------------------------

    def test_v050_receipts_are_kept_and_marked_unbound(self):
        with self.db() as db:                     # make this look like a v0.5.0 ledger
            db.executescript(UNLOCK_VERSION)
            db.execute("UPDATE ledger_meta SET value='0.5.0'")
            db.execute("INSERT INTO preservation_receipts(agent, receipt) VALUES('parent', 'old')")
            db.commit()
        self.runtime()
        with self.db() as db:
            self.assertEqual(db.execute("SELECT value FROM ledger_meta").fetchone()[0], LEDGER_VERSION)
            row = db.execute("SELECT checkpoint_digest, payer FROM preservation_receipts "
                             "WHERE receipt='old'").fetchone()
        self.assertEqual(row, (None, None))


if __name__ == "__main__":
    unittest.main()
