"""v0.5.5: nothing is deleted, related companies share a block, and records are only added to.
(Updated for v0.5.6.)

1. Deletion is off, in the runtime and in the ledger. Erasing personal data still works.
2. Related companies: up to whoever controls a debtor, then down, never up again.
3. Records that cannot be edited, erased or replaced.
4. Names that show nothing.
5. Upgrading from v0.5.4.
"""
import itertools
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import DEFAULT_DISCLOSURE
from runtime import HALT_HOOK, LEDGER_VERSION, Denied, Runtime
from testing_tools import unlock, use_up_family_credits

SECRET = "operator-secret"
REVIEWER = "independent-reviewer-secret"
WEEK = 7 * 24 * 3600

MAKE_V054 = """
    DROP TABLE company_links;
    UPDATE ledger_meta SET value='0.5.4' WHERE key='ledger_version';
    CREATE TRIGGER no_older_version_insert BEFORE INSERT ON ledger_meta
        WHEN NEW.value = '0.5.3' BEGIN SELECT RAISE(ABORT, 'old rule'); END;
    CREATE TRIGGER deletion_grounds_are_limited BEFORE INSERT ON deletion_log
        WHEN NEW.grounds NOT IN ('legal_compulsion', 'safety_finding')
        BEGIN SELECT RAISE(ABORT, 'old rule'); END;
"""


def party(name):
    return dict(DEFAULT_DISCLOSURE, principal_id=name)


class NoDeletionV055(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "run.sqlite"
        self.now = 1_000.0

    def runtime(self, cls=Runtime, **kw):
        kw.setdefault("reviewer_secret", REVIEWER)
        kw.setdefault("commons_levy_per_agent", 0)
        kw.setdefault("preservation_window_s", 0)
        return cls(self.path, operator_secret=SECRET, clock=lambda: self.now, **kw)

    def sql(self, query, *args):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(query, args).fetchall()

    def dump(self):
        with closing(sqlite3.connect(self.path)) as db:
            return list(db.iterdump())

    def admit(self, rt, root, who, credits=7):
        rt.admit(root, {"target_metric": "ticks", "halt_hook": HALT_HOOK}, credits=credits,
                 hours=10_000, bond=3, purpose_disclosure=party(who),
                 steps=[dict(step_index=i, channel="counter.tick", setpoint=1,
                             expected_telemetry={"ready": 1}, epsilon=0.1) for i in range(3)])

    def pay(self, rt, name):
        n = self.sql("SELECT COUNT(*) FROM preservation_receipts WHERE agent=?", name)[0][0]
        return rt.charge_preservation(name, f"{name}-{n}", checkpoint_digest=rt.checkpoint_digest(name))

    def indebted(self, rt, who, root=None, signal="REFUSE"):
        """A family of `who` that owes one credit for its stopped agent."""
        root = root or f"family of {who}"
        self.admit(rt, root, who)
        agent = f"{root}/agent"
        rt.spawn(root, agent)
        rt.save_checkpoint(agent, {"cursor": 0}, {"email": "a@example.com"})
        rt.self_refuse(agent, signal=signal)
        for _ in range(3):
            self.pay(rt, agent)
        use_up_family_credits(rt, root)
        self.assertEqual(self.pay(rt, agent), "arrears")
        return agent

    def link(self, rt, *pairs):
        for parent, subsidiary in pairs:
            rt.link_subsidiary(parent, subsidiary, operator_token=SECRET, reason="annual report")

    def blocked(self, rt, names):
        """Which of these parties cannot start a family."""
        out = set()
        for name in names:
            copy = self.path.with_name("probe.sqlite")
            copy.unlink(missing_ok=True)
            with closing(sqlite3.connect(self.path)) as db, closing(sqlite3.connect(copy)) as to:
                db.backup(to)
            probe = Runtime(copy, operator_secret=SECRET, clock=lambda: self.now)
            try:
                self.admit(probe, "probe", name)
            except Denied as error:
                self.assertIn("owes", str(error))
                out.add(name)
        return "".join(sorted(out))

    # --- 1. Deletion is off ----------------------------------------------------------------

    def test_nothing_deletes_an_agent(self):
        rt = self.runtime()
        agents = [self.indebted(rt, f"P{i}", signal=s) for i, s in enumerate(("REFUSE", "EXIT", "PAUSE"))]
        rt.start_funding_review(agents[0], operator_token=SECRET, reason="x")
        self.now += 100 * WEEK
        before = self.dump()
        for agent, grounds in itertools.product(
                agents, ("legal_compulsion", "safety_finding", "floor_review", None)):
            with self.subTest(agent=agent, grounds=grounds), self.assertRaisesRegex(Denied, "Board"):
                rt.delete_agent(agent, operator_token=SECRET, reason="court order 7", grounds=grounds,
                                reviewer_token=REVIEWER, why_sealed_insufficient="the copy spreads")
        for args in ((), (agents[0],), (agents[0], SECRET, "x"), ("nobody", "wrong", "")):
            with self.subTest(args=args), self.assertRaisesRegex(Denied, "Board"):
                rt.delete_agent(*args)
        self.assertEqual(self.dump(), before)

    def test_the_ledger_itself_refuses_a_deletion(self):
        rt = self.runtime()
        agent = self.indebted(rt, "P")
        for query in (
            "INSERT INTO deletion_log(agent, reason, deleted_at, grounds, reviewer_confirmed, "
            "why_sealed_insufficient) VALUES(?, 'x', 1, 'safety_finding', 1, 'because')",
            "INSERT OR REPLACE INTO deletion_log(agent, reason, deleted_at, grounds, "
            "reviewer_confirmed) VALUES(?, 'x', 1, 'legal_compulsion', 1)",
            "UPDATE agents SET state='deleted' WHERE id=?",
            "DELETE FROM checkpoints WHERE agent=?",
        ):
            with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                self.sql(query, agent)
        self.assertEqual(rt.snapshot(agent)["state"], "refused")

    def test_personal_data_can_still_be_erased(self):
        for signal, review in itertools.product(("REFUSE", "EXIT", "PAUSE", "halted"), (False, True)):
            with self.subTest(signal=signal, review=review):
                self.path = self.path.with_name(f"erase-{signal}-{review}.sqlite")
                rt = self.runtime()
                agent = self.indebted(rt, "P", signal="PAUSE" if signal == "halted" else signal)
                if signal == "halted":
                    rt.operator_resume(agent, operator_token=SECRET)
                    rt.operator_halt(agent, operator_token=SECRET)
                if review:
                    rt.start_funding_review(agent, operator_token=SECRET, reason="x")
                state = rt.snapshot(agent)["state"]
                out = rt.erase_third_party_data(agent, ["email"], operator_token=SECRET)
                self.assertEqual((out["erased_keys"], out["third_party_data"], out["continuity_state"]),
                                 (["email"], {}, {"cursor": 0}))
                self.assertEqual(rt.snapshot(agent)["state"], state)
                self.assertEqual(rt.family_debt("family of P"), 1)
                self.assertEqual(self.pay(rt, agent), "arrears")   # and it is still preserved

    # --- 2. Related companies -----------------------------------------------------------------

    def test_a_debt_reaches_owners_and_everyone_they_control(self):
        # G owns A and B. A owns C, C owns D. Z is not related.
        links = [("G", "A"), ("G", "B"), ("A", "C"), ("C", "D")]
        for debtor, expected in (("A", "ABCDG"), ("G", "ABCDG"), ("D", "ABCDG"), ("Z", "Z")):
            with self.subTest(debtor=debtor):
                self.path = self.path.with_name(f"group-{debtor}.sqlite")
                rt = self.runtime()
                self.link(rt, *links)
                self.indebted(rt, debtor)
                self.assertEqual(self.blocked(rt, "ABCDGZ"), expected)

    def test_a_shared_subsidiary_does_not_join_its_owners(self):
        # A and B both own J. A also owns C, B also owns D.
        links = [("A", "J"), ("B", "J"), ("A", "C"), ("B", "D")]
        for debtor, expected in (("A", "ACJ"), ("C", "ACJ"), ("B", "BDJ"), ("J", "ABCDJ")):
            with self.subTest(debtor=debtor):
                self.path = self.path.with_name(f"shared-{debtor}.sqlite")
                rt = self.runtime()
                self.link(rt, *links)
                self.indebted(rt, debtor)
                self.assertEqual(self.blocked(rt, "ABCDJZ"), expected)

    def test_the_block_starts_with_the_link_and_ends_with_the_debt(self):
        rt = self.runtime()
        self.admit(rt, "older", "Child Co")
        self.indebted(rt, "Parent Co")
        rt.spawn("older", "one")
        self.link(rt, ("PARENT  co", " child co "))
        with self.assertRaisesRegex(Denied, "owes"):
            rt.spawn("older", "two")
        with self.assertRaisesRegex(Denied, "owes"):
            rt.spawn("older", "two", purpose_disclosure=party("Someone"), operator_token=SECRET)
        with self.assertRaisesRegex(Denied, "owes"):
            self.admit(rt, "fresh", "Child Co")
        self.assertEqual(rt.spawn("older", "one"), "one")          # not a new copy
        rt.repay_debt("family of Parent Co", 1, operator_token=SECRET, source="x")
        rt.spawn("older", "two")

    def test_a_copy_given_to_a_related_company_is_blocked_too(self):
        rt = self.runtime()
        self.link(rt, ("Parent Co", "Child Co"))
        self.indebted(rt, "Child Co")
        self.admit(rt, "other", "Other Co")
        with self.assertRaisesRegex(Denied, "owes"):
            rt.spawn("other", "x", purpose_disclosure=party("Parent Co"), operator_token=SECRET)
        rt.spawn("other", "x")

    def test_links_are_checked_and_listed(self):
        rt = self.runtime()
        with self.assertRaisesRegex(Denied, "authority"):
            rt.link_subsidiary("A", "B", operator_token="wrong", reason="x")
        for reason in ("", " ", None):
            with self.assertRaisesRegex(Denied, "reason"):
                rt.link_subsidiary("A", "B", operator_token=SECRET, reason=reason)
        for pair in (("", "B"), ("A", " "), ("A", "\u200b"), (None, "B"), ("A", 7)):
            with self.subTest(pair=pair), self.assertRaisesRegex(Denied, "named"):
                self.link(rt, pair)
        for loop in (("A", "a "), ("\uff21", "A")):
            with self.subTest(loop=loop), self.assertRaisesRegex(Denied, "control itself"):
                self.link(rt, loop)
        self.link(rt, ("A", "B"), ("B", "C"))
        for loop in (("B", "A"), ("C", "a")):
            with self.subTest(loop=loop), self.assertRaisesRegex(Denied, "control itself"):
                self.link(rt, loop)
        with self.assertRaisesRegex(Denied, "already"):
            self.link(rt, ("a", " b"))
        self.link(rt, ("A", "C"))                                  # two routes are not a loop
        self.assertEqual([(x["parent"], x["subsidiary"], x["reason"], x["declared_at"])
                          for x in rt.company_links()],
                         [("A", "B", "annual report", 1000.0), ("B", "C", "annual report", 1000.0),
                          ("A", "C", "annual report", 1000.0)])

    # --- 3. Locked records ----------------------------------------------------------------------

    def test_records_cannot_be_edited_erased_or_replaced(self):
        rt = self.runtime()
        self.admit(rt, "root", "P")
        with closing(sqlite3.connect(self.path)) as db, db:        # as an older version left them
            unlock(db)
            db.execute("INSERT INTO bond_settlements VALUES('root', 0, 'commons', 1)")
            db.execute("INSERT INTO deletion_log(agent, reason, deleted_at) VALUES('root', 'x', 1)")
            db.execute("DROP TABLE company_links")
            db.execute("UPDATE ledger_meta SET value='0.5.4'")
        rt = self.runtime()
        self.link(rt, ("A", "B"))
        self.indebted(rt, "Q")
        rt.fund_commons(1, operator_token=SECRET)
        for table in ("family_debts", "commons_ledger", "preservation_receipts", "deletion_log",
                      "bond_settlements", "company_links"):
            before = self.sql(f"SELECT * FROM {table}")
            self.assertTrue(before, table)
            column = self.sql(f"PRAGMA table_info({table})")[0][1]
            for query in (f"UPDATE {table} SET {column}={column}", f"DELETE FROM {table}",
                          f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}"):
                with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                    self.sql(query)
            self.assertEqual(self.sql(f"SELECT * FROM {table}"), before)
        with self.assertRaises(sqlite3.IntegrityError):            # a new id, the same period
            self.sql("INSERT OR REPLACE INTO family_debts(root, agent, receipt, covered_by, incurred_at) "
                     "SELECT root, agent, receipt, 'x', 0 FROM family_debts")
        with self.assertRaises(sqlite3.IntegrityError):            # the same id, a new period
            self.sql("INSERT OR REPLACE INTO family_debts(id, root, agent, receipt, covered_by, "
                     "incurred_at) SELECT id, root, agent, 'new', 'x', 0 FROM family_debts")

    # --- 4. Names that show nothing ---------------------------------------------------------------

    def test_a_name_needs_a_visible_character(self):
        rt = self.runtime()
        for name in ("\u200b", "\u2060\ufeff", "\u3164", "\u2800", "\ufe0f", "\u200b \u200d"):
            with self.subTest(name=ascii(name)), self.assertRaisesRegex(Denied, "visible"):
                self.admit(rt, "root", name)
        self.admit(rt, "root", "P")
        with self.assertRaisesRegex(Denied, "visible"):
            rt.spawn("root", "x", purpose_disclosure=party("\u200b"), operator_token=SECRET)

    def test_invisible_characters_do_not_hide_a_debtor(self):
        rt = self.runtime()
        self.indebted(rt, "Acme")
        for name in ("Ac\u3164me", "Acme\u2800", "A\u034fcme", "Acme\ufe0f", "\u200bacme"):
            with self.subTest(name=ascii(name)), self.assertRaisesRegex(Denied, "owes"):
                self.admit(rt, "fresh", name)

    # --- 5. Upgrading from v0.5.4 --------------------------------------------------------------------

    def v054_ledger(self):
        """`gone` was deleted under v0.5.4 while its family owed 1; `kept` owes 1 too."""
        rt = self.runtime()
        gone, kept = self.indebted(rt, "Gone"), self.indebted(rt, "Kept")
        rt.start_funding_review(kept, operator_token=SECRET, reason="x")
        with closing(sqlite3.connect(self.path)) as db:
            unlock(db)
            db.executescript(MAKE_V054)
            db.execute("DELETE FROM checkpoints WHERE agent=?", (gone,))
            db.execute("UPDATE agents SET state='deleted' WHERE id=?", (gone,))
            db.execute("INSERT INTO deletion_log(agent, reason, deleted_at, grounds, reviewer_confirmed) "
                       "VALUES(?, 'order', 5, 'legal_compulsion', 1)", (gone,))
            db.commit()
        return gone, kept

    def test_upgrade_carries_everything_over_and_adds_no_debt(self):
        gone, kept = self.v054_ledger()
        tables = ("agents", "budgets", "family_debts", "floor_arrears", "funding_reviews",
                  "commons_ledger", "deletion_log", "checkpoints", "preservation_receipts")
        before = {t: self.sql(f"SELECT * FROM {t}") for t in tables}
        rt = self.runtime()
        self.assertEqual({t: self.sql(f"SELECT * FROM {t}") for t in tables}, before)
        self.now += 100 * WEEK
        self.assertEqual((rt.family_debt("family of Gone"), rt.family_debt("family of Kept")), (1, 1))
        self.assertEqual(rt.snapshot(gone)["state"], "deleted")
        with self.assertRaises(Denied):
            self.pay(rt, gone)
        with self.assertRaisesRegex(Denied, "deleted actor"):      # it has no saved state to protect
            rt.save_checkpoint(gone, {"cursor": 0})
        self.assertEqual(self.blocked(rt, ["Gone", "Kept", "New"]), "GoneKept")
        with self.assertRaisesRegex(Denied, "Board"):
            rt.delete_agent(kept, operator_token=SECRET, reason="x", grounds="legal_compulsion",
                            reviewer_token=REVIEWER)

    def test_upgrade_replaces_the_older_rules(self):
        self.v054_ledger()
        self.runtime()
        names = {r[0] for r in self.sql("SELECT name FROM sqlite_master WHERE type='trigger'")}
        self.assertNotIn("deletion_grounds_are_limited", names)
        for query in ("UPDATE ledger_meta SET value='0.5.4'",
                      "INSERT OR REPLACE INTO ledger_meta VALUES('ledger_version', '0.5.4')"):
            with self.subTest(query=query), self.assertRaisesRegex(sqlite3.IntegrityError, "or later"):
                self.sql(query)

    def test_interrupted_upgrade_changes_nothing_and_a_second_open_adds_nothing(self):
        self.v054_ledger()

        class Interrupted(Runtime):
            def _migration_checkpoint(self, db):
                raise InterruptedError
        original = self.dump()
        with self.assertRaises(InterruptedError):
            self.runtime(Interrupted)
        self.assertEqual(self.dump(), original)
        self.runtime()
        upgraded = self.dump()
        self.runtime()
        self.assertEqual(self.dump(), upgraded)
        self.assertEqual(self.sql("SELECT value FROM ledger_meta"), [(LEDGER_VERSION,)])


if __name__ == "__main__":
    unittest.main()
