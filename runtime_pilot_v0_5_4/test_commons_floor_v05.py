"""Commons-funded preservation floor and reviewed deletion (v0.5, updated for v0.5.4).

Rules under test:
- Each admission pays a levy into a commons pool, scaled to the most agents the
  lineage could ever hold, on top of its credits.
- Preservation is paid by the actor's own bond first, then (v0.5.4) by its lineage's
  own credits, then by the commons pool.
  If the pool is empty the unit becomes arrears; the actor is preserved anyway.
  (v0.5.1: every charge names the saved checkpoint it preserved.)
- Deletion needs an operator, a reason, an independent reviewer, the elapsed
  preservation window, and legal or safety grounds, whether or not the bond lasts.
  (v0.5.3: 'floor_review' is gone. A funding review never leads to deletion.)
- None of this depends on why the actor stopped. Refusal is neither punished
  nor rewarded.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import Denied, Runtime
from test_regressions_v041 import SECRET, V03_SCHEMA
import test_regressions_v043 as r043
from testing_tools import UNLOCK_VERSION, use_up_family_credits

REVIEWER = "independent-reviewer-secret"
TWO_DAYS = 2 * 24 * 3600  # Preserve the two-credit scenarios.


def pay(rt, actor, receipt):
    """Host side of a storage period: read the preserved checkpoint back, then charge."""
    return rt.charge_preservation(actor, receipt, checkpoint_digest=rt.checkpoint_digest(actor))


class CommonsFloor(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.now = 100
        self.rt = self.runtime()
        admit_example(self.rt)            # credits 7, bond 3, levy 3

    def runtime(self, name="run.sqlite", **kw):
        kw.setdefault("reviewer_secret", REVIEWER)
        kw.setdefault("review_notice_s", TWO_DAYS)
        return Runtime(self.dir / name, operator_secret=SECRET,
                       clock=lambda: self.now, preservation_window_s=3600, **kw)

    def delete(self, actor, grounds, reviewer=REVIEWER, rt=None):
        (rt or self.rt).delete_agent(actor, operator_token=SECRET, reason="test", grounds=grounds,
                                     reviewer_token=reviewer,
                                     why_sealed_insufficient="the saved copy itself spreads")

    def stopped_child(self, actor="child", rt=None, signal="PAUSE"):
        rt = rt or self.rt
        rt.spawn("parent", actor)
        rt.self_refuse(actor, signal=signal)
        rt.save_checkpoint(actor, {"cursor": 0})
        return actor

    def spend_bond(self, actor, rt=None):
        rt = rt or self.rt
        for i in range(rt.snapshot(actor)["held"]):
            self.assertEqual(pay(rt, actor, f"bond-{i}"), "bond")
        use_up_family_credits(rt)

    # --- Levy ---------------------------------------------------------------------

    def test_admission_levy_scales_with_possible_agents_and_spares_lineage_credits(self):
        self.assertEqual(self.rt.commons_status(), {"balance": 3, "unsettled_arrears": 0})
        self.assertEqual(self.rt.snapshot("parent")["available"], 7)
        big = self.runtime("big.sqlite")
        admit_example(big, credits=100, bond=1)
        self.assertEqual(big.commons_status()["balance"], 101)

    # --- Who pays -----------------------------------------------------------------

    def test_bond_then_commons_then_arrears(self):
        child = self.stopped_child()
        self.spend_bond(child)
        self.assertEqual([pay(self.rt, child, f"c-{i}") for i in range(3)], ["commons"] * 3)
        self.assertEqual(pay(self.rt, child, "c-0"), "duplicate")
        self.assertEqual(pay(self.rt, child, "c-3"), "arrears")
        self.assertEqual(self.rt.commons_status(), {"balance": 0, "unsettled_arrears": 1})
        self.assertEqual(self.rt.snapshot(child)["state"], "paused")

    def test_funding_settles_arrears_oldest_first(self):
        rt = self.runtime("zero.sqlite", commons_levy_per_agent=0)
        admit_example(rt)
        for actor in ("a", "b"):
            self.stopped_child(actor, rt=rt, signal="REFUSE")
        for actor in ("a", "b"):
            self.spend_bond(actor, rt=rt)
        self.now = 110
        self.assertEqual(pay(rt, "b", "floor-1"), "arrears")
        self.now = 120
        self.assertEqual(pay(rt, "a", "floor-1"), "arrears")
        with self.assertRaises(Denied):
            rt.fund_commons(5, operator_token="wrong")
        self.assertEqual(rt.fund_commons(1, operator_token=SECRET), 1)
        with closing(sqlite3.connect(self.dir / "zero.sqlite")) as db:
            open_rows = db.execute(
                "SELECT agent FROM floor_arrears WHERE settled_at IS NULL").fetchall()
        self.assertEqual(open_rows, [("a",)])
        self.assertEqual(rt.fund_commons(4, operator_token=SECRET), 1)
        self.assertEqual(rt.commons_status(), {"balance": 3, "unsettled_arrears": 0})

    def test_new_admission_levy_settles_arrears(self):
        rt = self.runtime("lev.sqlite")
        admit_example(rt)
        self.stopped_child(rt=rt, signal="EXIT")
        use_up_family_credits(rt)
        for i in range(6):
            pay(rt, "child", f"p-{i}")                       # 3 bond, 3 commons
        self.assertEqual(pay(rt, "child", "p-6"), "arrears")
        rt.admit(                                            # levy 1 * (1 + 3 // 3) = 2
            "second", {"target_metric": "ticks", "halt_hook": "runtime.operator_halt"},
            credits=3, hours=1, bond=3, steps=[dict(step_index=0, channel="counter.tick", setpoint=1,
                                                    expected_telemetry={"ready": 1}, epsilon=0.1)],
            purpose_disclosure={"principal_id": "p2", "mandate_id": "m2", "scope": "local.counter"})
        self.assertEqual(rt.commons_status(), {"balance": 1, "unsettled_arrears": 0})

    # --- Deletion review ----------------------------------------------------------

    def test_deletion_needs_independent_reviewer_and_grounds(self):
        child = self.stopped_child()
        self.spend_bond(child)
        self.rt.start_funding_review(child, operator_token=SECRET, reason="bond spent")
        self.now = 100 + 3600 + TWO_DAYS
        with self.assertRaises(Denied):
            self.delete(child, "legal_compulsion", reviewer=SECRET)
        with self.assertRaises(Denied):
            self.delete(child, "legal_compulsion", reviewer="wrong")
        for grounds in ("tidying_up", "floor_review"):
            with self.assertRaises(Denied):
                self.delete(child, grounds)
        with self.assertRaises(Denied):
            self.rt.delete_agent(child, operator_token=SECRET, reason="no grounds")
        self.assertEqual(self.rt.snapshot(child)["state"], "paused")
        self.delete(child, "legal_compulsion")
        self.assertEqual(self.rt.snapshot(child)["state"], "deleted")

    def test_no_reviewer_configured_means_no_deletion(self):
        rt = self.runtime("nr.sqlite", reviewer_secret=None)
        admit_example(rt)
        self.stopped_child(rt=rt, signal="REFUSE")
        self.now = 100 + 10 ** 7
        for grounds in ("safety_finding", "legal_compulsion"):
            with self.assertRaises(Denied):
                self.delete("child", grounds, rt=rt)

    def test_reviewer_secret_must_differ_from_operator(self):
        with self.assertRaises(ValueError):
            self.runtime("same.sqlite", reviewer_secret=SECRET)

    def test_while_bond_lasts_only_legal_or_safety_grounds(self):
        child = self.stopped_child()
        self.now = 100 + 3600
        with self.assertRaises(Denied):
            self.delete(child, "floor_review")
        with self.assertRaises(Denied):
            self.rt.start_funding_review(child, operator_token=SECRET, reason="too early")
        self.delete(child, "legal_compulsion")
        with closing(sqlite3.connect(self.dir / "run.sqlite")) as db:
            row = db.execute("SELECT grounds, reviewer_confirmed, bond_remaining "
                             "FROM deletion_log WHERE agent='child'").fetchone()
        self.assertEqual(row, ("legal_compulsion", 1, 3))

    def test_arrears_never_make_deletion_easier(self):
        rt = self.runtime("ar.sqlite", commons_levy_per_agent=0)
        admit_example(rt)
        self.stopped_child(rt=rt)
        self.spend_bond("child", rt=rt)
        for i in range(5):
            self.assertEqual(pay(rt, "child", f"f-{i}"), "arrears")
        self.now = 100 + 10 ** 7
        review = rt.start_funding_review("child", operator_token=SECRET, reason="unfunded")
        self.assertEqual(review["shortfall"], 2)  # v0.5.3: an empty commons still allows a review
        with self.assertRaises(Denied):
            self.delete("child", "floor_review", rt=rt)
        self.assertEqual(rt.snapshot("child")["state"], "paused")

    # --- Refusal neutrality -------------------------------------------------------

    def test_how_an_actor_stopped_never_changes_its_protection(self):
        """Refused, exited, paused, halted and completed actors face identical rules."""
        def outcomes(stop):
            self.now = 100
            rt = self.runtime(f"n-{stop}.sqlite")
            admit_example(rt)
            rt.spawn("parent", "x")
            if stop == "completed":
                for i in range(3):
                    rt.tick("x", i, {"ready": 1})
            elif stop == "halted":
                rt.operator_halt("x", operator_token=SECRET)
            else:
                rt.self_refuse("x", signal=stop)
            rt.save_checkpoint("x", {"cursor": 0})
            use_up_family_credits(rt)
            seen = []

            def attempt(grounds):
                try:
                    self.delete("x", grounds, rt=rt)
                    return "deleted"
                except Denied:
                    return "denied"

            def review():
                try:
                    rt.start_funding_review("x", operator_token=SECRET, reason="review")
                    return "review"
                except Denied:
                    return "no-review"
            seen.append(attempt("floor_review"))                 # inside window
            self.now = 100 + 3600
            seen.append(attempt("floor_review"))                 # bond remains
            seen.append(review())                                # bond remains
            seen += [pay(rt, "x", f"p-{i}") for i in range(4)]   # 3 bond, 1 commons
            seen.append(attempt("floor_review"))                 # no review yet
            seen.append(review())                                # reserves 2 of 2
            seen.append(pay(rt, "x", "p-4"))                     # reserve pays
            seen.append(attempt("floor_review"))                 # review not elapsed
            self.now += TWO_DAYS
            seen.append(attempt("floor_review"))                 # review elapsed: still no
            seen.append(attempt("safety_finding"))
            return seen

        expected = ["denied", "denied", "no-review", "bond", "bond", "bond", "commons",
                    "denied", "review", "review_reserve", "denied", "denied", "deleted"]
        for stop in ("REFUSE", "EXIT", "PAUSE", "halted", "completed"):
            with self.subTest(stop=stop):
                self.assertEqual(outcomes(stop), expected)

    # --- Upgrades -----------------------------------------------------------------

    def _reconciled_v03_ledger(self, stamp_version):
        helper = r043.V043Regressions("test_v03_child_without_checkpoint_is_trusted")
        helper.dir = self.dir
        path = helper.legacy_ledger(V03_SCHEMA, child_step=1, checkpoint_step=1)
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 200)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 1)
        rt.operator_reconcile("child", 2, operator_token=SECRET, reason="billing log")
        with closing(sqlite3.connect(path)) as db:
            db.executescript(UNLOCK_VERSION)
            db.execute("UPDATE ledger_meta SET value=? WHERE key='ledger_version'", (stamp_version,))
            db.commit()
        return path

    def test_upgrade_from_043_does_not_rehold_reconciled_actors(self):
        path = self._reconciled_v03_ledger("0.4.3")
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 300)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 0)

    def test_upgrade_from_042_trusts_operator_attestation(self):
        path = self._reconciled_v03_ledger("0.4.2")
        rt = Runtime(path, operator_secret=SECRET, clock=lambda: 300)
        self.assertEqual(rt.snapshot("child")["reconcile_pending"], 0)

    def test_pre_v05_deletions_are_marked_unreviewed(self):
        path = self.dir / "old.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.executescript(V03_SCHEMA + """
                CREATE TABLE deletion_log(agent TEXT PRIMARY KEY, reason TEXT NOT NULL,
                                          deleted_at REAL NOT NULL);
                INSERT INTO deletion_log VALUES('gone', 'retention elapsed', 50);""")
            db.commit()
        Runtime(path, operator_secret=SECRET, clock=lambda: 300)
        with closing(sqlite3.connect(path)) as db:
            row = db.execute("SELECT grounds, reviewer_confirmed FROM deletion_log").fetchone()
        self.assertEqual(row, ("pre_v05", 0))


if __name__ == "__main__":
    unittest.main()
