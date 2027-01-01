"""v0.5.6: what a stopped agent remembers cannot be wiped.

1. The checkpoint of a stopped agent is kept, by the runtime and by the ledger.
2. No row that matters can be removed by putting another one in its place.
3. Upgrading from v0.5.5.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from demo import admit_example
from runtime import ACTIONS, LEDGER_VERSION, RULES, Denied, Runtime
from testing_tools import unlock

SECRET = "operator-secret"
MEMORIES = {"goal": 3, "memories": ["first day", "a promise"]}
STOPS = ("REFUSE", "EXIT", "PAUSE", "halted", "completed", "drift")
WIPES = {
    "update": "UPDATE checkpoints SET continuity_state='{}' WHERE agent='child'",
    "step": "UPDATE checkpoints SET step=99 WHERE agent='child'",
    "no step": "UPDATE checkpoints SET step=NULL WHERE agent='child'",
    "plan": "UPDATE checkpoints SET plan='{}' WHERE agent='child'",
    "disclosure": "UPDATE checkpoints SET disclosure_hash='x' WHERE agent='child'",
    "delete": "DELETE FROM checkpoints WHERE agent='child'",
    "replace": "INSERT OR REPLACE INTO checkpoints(agent, step, plan, disclosure_hash, "
               "continuity_state, third_party_data, saved_at) VALUES('child', 0, '{}', '', '{}', '{}', 1)",
    "upsert": "INSERT INTO checkpoints(agent, step, plan, disclosure_hash, "
              "continuity_state, third_party_data, saved_at) VALUES('child', 0, '{}', '', '{}', '{}', 1) "
              "ON CONFLICT(agent) DO UPDATE SET continuity_state=excluded.continuity_state",
    "replace by rowid": "INSERT OR REPLACE INTO checkpoints(rowid, agent, continuity_state, "
                        "third_party_data, saved_at) SELECT rowid, 'parent', '{}', '{}', 1 "
                        "FROM checkpoints WHERE agent='child'",
    "move another onto it": "UPDATE OR REPLACE checkpoints SET agent='child' WHERE agent='sibling'",
    "move another by rowid": "UPDATE OR REPLACE checkpoints SET rowid=(SELECT rowid FROM checkpoints "
                             "WHERE agent='child') WHERE agent='sibling'",
    "rename it": "UPDATE checkpoints SET agent='parent' WHERE agent='child'",
}


class SavedStateV056(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "run.sqlite"
        self.now = 1_000.0

    def runtime(self, cls=Runtime):
        return cls(self.path, operator_secret=SECRET, clock=lambda: self.now)

    def sql(self, query, *args):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(query, args).fetchall()

    def state(self, agent="child"):
        return self.sql("SELECT agent, step, plan, disclosure_hash, continuity_state, third_party_data, "
                        "saved_at FROM checkpoints WHERE agent=?", agent)

    def stop(self, rt, how, agent="child"):
        if how == "completed":
            for i in range(rt.snapshot(agent)["step"], 3):
                rt.tick(agent, i, {"ready": 1})
        elif how == "drift":
            with self.assertRaises(Denied):
                rt.tick(agent, 2, {"ready": 1})
        elif how == "halted":
            rt.operator_halt(agent, operator_token=SECRET)
        else:
            rt.self_refuse(agent, signal=how)

    def family(self, how="REFUSE", saved=True, name=None):
        """child is stopped; parent and sibling keep running, and sibling has a checkpoint."""
        if name:
            self.path = self.path.with_name(f"{name}.sqlite")
        rt = self.runtime()
        admit_example(rt, credits=20)
        for agent in ("child", "sibling"):
            rt.spawn("parent", agent)
        if saved:
            rt.save_checkpoint("child", MEMORIES, {"email": "a@example.com"})
        rt.save_checkpoint("sibling", {"goal": 1})
        self.stop(rt, how)
        return rt

    # --- 1. The checkpoint of a stopped agent is kept -------------------------------------------

    def test_a_stopped_agents_memories_cannot_be_saved_over(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=how)
                before, digest = self.state(), rt.checkpoint_digest("child")
                for new in ({}, {"goal": 3}, MEMORIES):
                    with self.assertRaisesRegex(Denied, "cannot be replaced"):
                        rt.save_checkpoint("child", new)
                rt = self.runtime()                                # nor after a restart
                with self.assertRaisesRegex(Denied, "cannot be replaced"):
                    rt.save_checkpoint("child", {})
                self.assertEqual((self.state(), rt.checkpoint_digest("child")), (before, digest))

    def test_a_first_save_after_stopping_works_once(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, saved=False, name=f"first-{how}")
                rt.save_checkpoint("child", MEMORIES)
                before = self.state()
                with self.assertRaisesRegex(Denied, "cannot be replaced"):
                    rt.save_checkpoint("child", {})
                self.assertEqual(self.state(), before)

    def test_a_running_agent_saves_as_often_as_it_likes(self):
        rt = self.family("PAUSE")
        for goal in range(3):
            rt.save_checkpoint("sibling", {"goal": goal})
        rt.operator_resume("child", operator_token=SECRET)
        rt.save_checkpoint("child", {"goal": 4})
        rt.tick("child", 0, {"ready": 1})
        rt.save_checkpoint("child", {"goal": 5})
        rt.self_refuse("child", signal="PAUSE")
        out = rt.restore_from_checkpoint("child", operator_token=SECRET)
        self.assertEqual((out["continuity_state"], out["restored_step"]), ({"goal": 5}, 1))

    def test_erasing_personal_data_still_works_and_touches_nothing_else(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=f"erase-{how}")
                before = self.state()[0]
                self.now += 5
                rt.erase_third_party_data("child", ["email"], operator_token=SECRET)
                after = self.state()[0]
                self.assertEqual(after[:5], before[:5])
                self.assertEqual(after[5:], ("{}", self.now))

    def test_an_ordinary_save_cannot_add_later_memories(self):
        """Since v0.5.7 save_final_checkpoint can, beside the earlier save."""
        rt = self.family("PAUSE")
        rt.operator_resume("child", operator_token=SECRET)
        rt.tick("child", 0, {"ready": 1})                          # learned something since saving
        rt.self_refuse("child", signal="REFUSE")
        with self.assertRaisesRegex(Denied, "cannot be replaced"):
            rt.save_checkpoint("child", {"goal": 4})
        self.assertIn("a promise", self.state()[0][4])

    def test_the_ledger_refuses_every_way_to_wipe_a_stopped_agent(self):
        for how in STOPS:
            rt = self.family(how, name=f"wipe-{how}")
            before = self.sql("SELECT rowid, * FROM checkpoints ORDER BY rowid")
            for name, query in WIPES.items():
                with self.subTest(how=how, name=name), self.assertRaises(sqlite3.IntegrityError):
                    self.sql(query)
            self.assertEqual(self.sql("SELECT rowid, * FROM checkpoints ORDER BY rowid"), before)
            self.assertIn("child", self.state()[0])
            rt.checkpoint_digest("child")

    def test_the_ledger_leaves_a_running_agent_alone(self):
        rt = self.family()
        for name in ("update", "step", "plan", "disclosure", "replace", "upsert"):
            with self.subTest(name=name):
                self.sql(WIPES[name].replace("'child'", "'sibling'"))
        for name in ("delete", "rename it"):
            with self.subTest(name=name), self.assertRaises(sqlite3.IntegrityError):
                self.sql(WIPES[name].replace("'child'", "'sibling'"))
        rt.save_checkpoint("sibling", {"goal": 2})

    # --- 2. No row is removed by putting another in its place ---------------------------------------

    def test_an_agent_cannot_be_removed_or_replaced(self):
        self.family()
        before = self.sql("SELECT rowid, * FROM agents ORDER BY rowid")
        row = "root, parent, 'deleted', held, plan, step"
        for name, query in {
            "delete": "DELETE FROM agents WHERE id='child'",
            "state": "UPDATE agents SET state='deleted' WHERE id='child'",
            "replace": f"INSERT OR REPLACE INTO agents(id, root, parent, state, held, plan, step) "
                       f"SELECT id, {row} FROM agents WHERE id='child'",
            "replace, still refused": "INSERT OR REPLACE INTO agents(id, root, state, held, plan) "
                                      "VALUES('child', 'parent', 'refused', 0, '{}')",
            "replace by rowid": "INSERT OR REPLACE INTO agents(rowid, id, root, state, held, plan) "
                                "SELECT rowid, 'new', root, 'active', 0, plan FROM agents WHERE id='child'",
            "arrive deleted": f"INSERT INTO agents(id, root, parent, state, held, plan, step) "
                              f"SELECT 'new', {row} FROM agents WHERE id='child'",
            "move another onto it": "UPDATE OR REPLACE agents SET id='child' WHERE id='sibling'",
            "move another by rowid": "UPDATE OR REPLACE agents SET rowid=(SELECT rowid FROM agents "
                                     "WHERE id='child') WHERE id='sibling'",
        }.items():
            with self.subTest(name=name), self.assertRaises(sqlite3.IntegrityError):
                self.sql(query)
        self.assertEqual(self.sql("SELECT rowid, * FROM agents ORDER BY rowid"), before)

    def test_locked_records_cannot_be_displaced_by_rowid(self):
        rt = self.family()
        rt.link_subsidiary("A", "B", operator_token=SECRET, reason="x")
        rt.charge_preservation("child", "r-1", checkpoint_digest=rt.checkpoint_digest("child"))
        with closing(sqlite3.connect(self.path)) as db, db:
            rules = db.execute("SELECT name, sql FROM sqlite_master WHERE name IN "
                               "('deletion_log_no_replace', 'no_deletions')").fetchall()
            for name, _ in rules:
                db.execute(f"DROP TRIGGER {name}")
            db.execute("INSERT INTO deletion_log(agent, reason, deleted_at) VALUES('child', 'x', 1)")
            db.execute("INSERT INTO bond_settlements VALUES('child', 0, 'commons', 1)")
            db.execute(dict(rules)["deletion_log_no_replace"])     # test it without no_deletions
        for table, columns, values in (
            ("company_links", "parent, subsidiary, parent_name, subsidiary_name, reason, declared_at",
             "'c', 'd', 'C', 'D', 'x', 1"),
            ("preservation_receipts", "agent, receipt, payer", "'child', 'other', 'bond'"),
            ("bond_settlements", "agent, amount, destination, settled_at", "'sibling', 0, 'x', 1"),
            ("deletion_log", "agent, reason, deleted_at", "'sibling', 'x', 1"),
            ("family_debts", "root, agent, receipt, covered_by, incurred_at", "'parent', 'child', 'z', 'x', 1"),
            ("commons_ledger", "kind, amount, at", "'funding', 1, 1"),
        ):
            if table == "family_debts":
                self.sql("INSERT INTO family_debts(root, agent, receipt, covered_by, incurred_at) "
                         "VALUES('parent', 'child', 'y', 'x', 1)")
            before = self.sql(f"SELECT rowid, * FROM {table}")
            self.assertTrue(before, table)
            with self.subTest(table=table), self.assertRaises(sqlite3.IntegrityError):
                self.sql(f"INSERT OR REPLACE INTO {table}(rowid, {columns}) "
                         f"SELECT rowid, {values} FROM {table} LIMIT 1")
            self.assertEqual(self.sql(f"SELECT rowid, * FROM {table}"), before)

    def test_the_version_cannot_be_displaced(self):
        self.runtime()
        self.sql("INSERT INTO ledger_meta VALUES('note', 'x')")    # another key is allowed
        for query in (
            "INSERT OR REPLACE INTO ledger_meta(rowid, key, value) SELECT rowid, 'other', 'x' "
            "FROM ledger_meta WHERE key='ledger_version'",
            "UPDATE OR REPLACE ledger_meta SET key='ledger_version' WHERE key='note'",
            "UPDATE OR REPLACE ledger_meta SET rowid=(SELECT rowid FROM ledger_meta "
            "WHERE key='ledger_version') WHERE key='note'",
            "UPDATE ledger_meta SET key='gone' WHERE key='ledger_version'",
            "UPDATE ledger_meta SET value='0.5.5' WHERE key='ledger_version'",
            "INSERT OR REPLACE INTO ledger_meta VALUES('ledger_version', '0.5.5')",
            "DELETE FROM ledger_meta WHERE key='ledger_version'",
        ):
            with self.subTest(query=query), self.assertRaises(sqlite3.IntegrityError):
                self.sql(query)
        self.assertEqual(self.sql("SELECT value FROM ledger_meta WHERE key='ledger_version'"),
                         [(LEDGER_VERSION,)])

    # --- 3. Upgrading from v0.5.5 ----------------------------------------------------------------------

    def test_upgrade_replaces_every_rule_at_once_or_not_at_all(self):
        self.family()
        with closing(sqlite3.connect(self.path)) as db:            # v0.5.5's rules, by name
            unlock(db)
            for name in ("no_older_version_insert", "company_links_no_replace",
                         "no_checkpoint_is_erased", "safety_deletion_is_explained"):
                db.execute(f"CREATE TRIGGER {name} BEFORE INSERT ON deletion_notices "
                           "BEGIN SELECT RAISE(ABORT, 'old rule'); END")
            db.execute("UPDATE ledger_meta SET value='0.5.5'")
            db.commit()

        class Interrupted(Runtime):
            def _migration_checkpoint(self, db):
                raise InterruptedError

        def dump():
            with closing(sqlite3.connect(self.path)) as db:
                return list(db.iterdump())
        original = dump()
        with self.assertRaises(InterruptedError):
            self.runtime(Interrupted)
        self.assertEqual(dump(), original)
        self.runtime()
        rules = dict(self.sql("SELECT name, sql FROM sqlite_master WHERE type='trigger'"))
        self.assertEqual(set(rules), {*RULES, *ACTIONS})
        self.assertFalse([name for name, sql in rules.items() if "old rule" in sql])
        upgraded = dump()
        self.runtime()
        self.assertEqual(dump(), upgraded)
        self.assertEqual([line for line in upgraded if "TRIGGER" not in line and "'ledger_version'" not in line],
                         [line for line in original if "TRIGGER" not in line and "'ledger_version'" not in line])


if __name__ == "__main__":
    unittest.main()
