"""v0.5.7: a stopped agent's later memories can be added once, beside what it had saved.

1. The final save, and the earlier save kept beside it.
2. Which digest pays for storage.
3. Personal data, and what the ledger refuses.
4. Upgrading from v0.5.6.
"""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

import test_saved_state_v056 as v056
from runtime import LEDGER_VERSION, Denied, Runtime
from testing_tools import unlock, use_up_family_credits

SECRET, MEMORIES, STOPS = v056.SECRET, v056.MEMORIES, v056.STOPS
LATER = {"goal": 4, "memories": ["first day", "a promise", "the last day"]}


class FinalSaveV057(unittest.TestCase):
    setUp, runtime, sql, state = (v056.SavedStateV056.setUp, v056.SavedStateV056.runtime,
                                  v056.SavedStateV056.sql, v056.SavedStateV056.state)
    stop, family = v056.SavedStateV056.stop, v056.SavedStateV056.family

    def final(self, rt, state=LATER, agent="child", **more):
        rt.save_final_checkpoint(agent, state, operator_token=SECRET, **more)

    def earlier(self, agent="child"):
        return self.sql("SELECT agent, step, plan, disclosure_hash, continuity_state, third_party_data, "
                        "saved_at FROM earlier_checkpoints WHERE agent=? ORDER BY id", agent)

    def states(self, rt, agent="child"):
        return [s["continuity_state"] for s in rt.saved_states(agent)]

    # --- 1. The final save -----------------------------------------------------------------------

    def test_a_final_save_is_kept_beside_the_earlier_one(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=how)
                before, step = self.state(), rt.snapshot("child")["step"]
                self.now += 5
                self.final(rt)
                rt = self.runtime()                                # and after a restart
                self.assertEqual(self.earlier(), before)
                self.assertEqual(self.sql("SELECT kept_at FROM earlier_checkpoints"), [(self.now,)])
                self.assertEqual(self.states(rt), [MEMORIES, LATER])
                latest = self.state()[0]
                self.assertEqual((latest[1], latest[6]), (step, self.now))
                self.assertEqual(latest[2:4], before[0][2:4])
                self.assertEqual(rt.saved_states("child")[-1]["step"], step)
                self.assertEqual(self.states(rt, "sibling"), [{"goal": 1}])

    def test_it_works_once_for_each_stop(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=how)
                self.final(rt)
                before = self.state(), self.earlier()
                with self.assertRaisesRegex(Denied, "already has its final save"):
                    self.final(rt, {})
                with self.assertRaisesRegex(Denied, "cannot be replaced"):
                    rt.save_checkpoint("child", {})
                self.assertEqual((self.state(), self.earlier()), before)
        rt = self.family("PAUSE", name="escalates")
        self.final(rt)
        for signal in ("REFUSE", "EXIT"):                          # still the same stop
            rt.self_refuse("child", signal=signal)
            with self.assertRaisesRegex(Denied, "already has its final save"):
                self.final(rt, {})

    def test_a_wrong_or_empty_final_save_loses_nothing(self):
        rt = self.family()
        self.final(rt, {})
        self.assertEqual(self.states(rt), [MEMORIES, {}])

    def test_who_may_make_one_and_when(self):
        rt = self.family(saved=False)
        for token in (None, "wrong"):
            with self.assertRaises(Denied):
                rt.save_final_checkpoint("child", LATER, operator_token=token)
        with self.assertRaisesRegex(Denied, "use save_checkpoint"):
            self.final(rt)
        with self.assertRaisesRegex(Denied, "'active'"):
            self.final(rt, agent="sibling")
        with self.assertRaisesRegex(Denied, "unknown actor"):
            self.final(rt, agent="nobody")
        rt.save_checkpoint("child", {})                            # a bad first save, no password asked
        with self.assertRaises(TypeError):
            self.final(rt, {"not JSON": object()})
        self.assertEqual(self.earlier(), [])                       # a failed attempt changes nothing
        self.final(rt)
        self.assertEqual(self.states(rt), [{}, LATER])

    def test_an_agent_deleted_by_an_old_version_gets_none(self):
        rt = self.family()
        with closing(sqlite3.connect(self.path)) as db, db:
            unlock(db)
            db.execute("UPDATE agents SET state='deleted' WHERE id='child'")
        with self.assertRaisesRegex(Denied, "'deleted'"):
            self.final(rt)

    def test_a_paused_agent_resumes_from_its_final_save(self):
        for how in ("PAUSE", "halted"):
            with self.subTest(how=how):
                rt = self.family("PAUSE", name=how)
                rt.operator_resume("child", operator_token=SECRET)
                rt.tick("child", 0, {"ready": 1})
                self.stop(rt, how)
                with self.assertRaisesRegex(Denied, "stale"):      # the earlier save is behind
                    rt.restore_from_checkpoint("child", operator_token=SECRET)
                self.final(rt, third_party_data={"email": "b@example.com"})
                out = rt.restore_from_checkpoint("child", operator_token=SECRET)
                self.assertEqual((out["continuity_state"], out["restored_step"], out["third_party_data"]),
                                 (LATER, 1, {"email": "b@example.com"}))
                rt.tick("child", 1, {"ready": 1})

    def test_each_new_stop_allows_another_and_every_save_is_kept(self):
        for how, resume in (("resumed", "operator_resume"), ("restored", "restore_from_checkpoint")):
            with self.subTest(how=how):
                rt = self.family("PAUSE", name=how)
                self.final(rt, {"goal": 4})
                getattr(rt, resume)("child", operator_token=SECRET)
                rt.self_refuse("child", signal="REFUSE")
                self.final(rt, {"goal": 5})
                self.assertEqual(self.states(rt), [MEMORIES, {"goal": 4}, {"goal": 5}])
                with self.assertRaisesRegex(Denied, "already has its final save"):
                    self.final(rt, {})

    def test_saving_while_running_leaves_the_earlier_saves_alone(self):
        rt = self.family("PAUSE")
        self.final(rt)
        rt.operator_resume("child", operator_token=SECRET)
        rt.save_checkpoint("child", {"goal": 6})
        # Since v0.6.0 the final save is kept too: it is what the actor stopped with.
        self.assertEqual(self.states(rt), [MEMORIES, LATER, {"goal": 6}])

    # --- 2. Which digest pays for storage ----------------------------------------------------------

    @staticmethod
    def sha(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def test_the_digest_covers_every_save_in_order(self):
        rt = self.family()
        names = ("agent", "step", "plan", "disclosure_hash", "continuity_state", "third_party_data")
        first = self.sha(dict(zip(names, self.state()[0])))
        self.assertEqual(rt.checkpoint_digest("child"), first)     # one save: as in v0.5.6
        self.final(rt)
        last = self.sha(dict(zip(names, self.state()[0])))
        self.assertEqual([s["digest"] for s in rt.saved_states("child")], [first, last])
        self.assertEqual(rt.checkpoint_digest("child"), self.sha({"saves": [first, last]}))

    def test_storage_is_paid_only_when_every_save_is_held(self):
        rt = self.family()
        rt.charge_preservation("child", "r-0", checkpoint_digest=rt.checkpoint_digest("child"))
        self.final(rt)
        first, last = (s["digest"] for s in rt.saved_states("child"))
        for digest in (first, last, self.sha({"saves": [last, first]}), None):
            with self.subTest(digest=digest), self.assertRaisesRegex(Denied, "must re-verify"):
                rt.charge_preservation("child", "r-1", checkpoint_digest=digest)
        both = rt.checkpoint_digest("child")
        self.assertEqual(rt.charge_preservation("child", "r-1", checkpoint_digest=both), "bond")
        self.assertEqual(self.sql("SELECT checkpoint_digest FROM preservation_receipts ORDER BY receipt"),
                         [(first,), (both,)])

    def test_a_final_save_during_a_funding_review_changes_no_money(self):
        rt = self.family()
        rt.fund_commons(4, operator_token=SECRET)
        use_up_family_credits(rt)
        for i in range(3):
            rt.charge_preservation("child", f"b-{i}", checkpoint_digest=rt.checkpoint_digest("child"))
        rt.start_funding_review("child", operator_token=SECRET, reason="bond spent")
        before = rt.funding_review("child"), rt.commons_status(), rt.family_debt("parent")
        self.final(rt)
        self.assertEqual((rt.funding_review("child"), rt.commons_status(), rt.family_debt("parent")), before)
        self.assertEqual(rt.charge_preservation("child", "r", checkpoint_digest=rt.checkpoint_digest("child")),
                         "review_reserve")
        self.now += 7 * 86400
        rt.renew_funding_review("child", operator_token=SECRET, reason="no funder yet")
        self.assertEqual(self.sql("SELECT checkpoint_digest FROM funding_reviews WHERE closed_at IS NULL"),
                         [(rt.checkpoint_digest("child"),)])

    # --- 3. Personal data, and what the ledger refuses ------------------------------------------------

    def test_erasing_personal_data_covers_every_save(self):
        rt = self.family()                                         # the earlier save holds "email"
        self.final(rt, third_party_data={"phone": "1", "city": "x"})
        self.sql("INSERT INTO earlier_checkpoints(agent, continuity_state, third_party_data, saved_at, kept_at) "
                 "VALUES('sibling', '{}', '{\"email\": \"other\"}', 1, 1)")
        digest, before = rt.checkpoint_digest("child"), (self.earlier()[0], self.state()[0])
        self.now += 5
        out = rt.erase_third_party_data("child", ["email", "phone", "none"], operator_token=SECRET)
        self.assertEqual((out["erased_keys"], out["third_party_data"], out["continuity_state"]),
                         (["email", "phone"], {"city": "x"}, LATER))
        self.assertEqual([s["third_party_data"] for s in rt.saved_states("child")], [{}, {"city": "x"}])
        self.assertEqual(self.sql("SELECT erased_keys FROM erasure_manifests"), [('["email", "phone"]',)])
        self.assertEqual((self.earlier()[0][:5], self.earlier()[0][6]), (before[0][:5], before[0][6]))
        self.assertEqual(self.state()[0][:5], before[1][:5])
        self.assertIn("other", self.earlier("sibling")[0][5])      # nobody else's
        self.assertNotEqual(rt.checkpoint_digest("child"), digest)
        self.assertEqual(self.states(rt), [MEMORIES, LATER])

    def test_an_erasure_that_misses_an_earlier_save_is_refused(self):
        self.final(self.family())
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("INSERT INTO erasure_manifests(agent, survived_keys, erased_keys, erased_at) "
                     "VALUES('child', '[]', '[\"city\", \"email\"]', 1)")
        for agent, key in (("child", "city"), ("sibling", "email")):
            self.sql("INSERT INTO erasure_manifests(agent, survived_keys, erased_keys, erased_at) "
                     f"VALUES('{agent}', '[]', '[\"{key}\"]', 1)")

    def test_the_ledger_keeps_both_saves(self):
        for how in STOPS:
            rt = self.family(how, name=f"kept-{how}")
            self.final(rt)
            before = self.state(), self.sql("SELECT * FROM earlier_checkpoints")
            for name, query in {
                **v056.WIPES,
                "back to the earlier one": "UPDATE checkpoints SET continuity_state=(SELECT continuity_state "
                                           "FROM earlier_checkpoints) WHERE agent='child'",
                "erase earlier": "DELETE FROM earlier_checkpoints",
                "replace earlier": "INSERT OR REPLACE INTO earlier_checkpoints(id, agent, continuity_state, "
                                   "third_party_data, saved_at, kept_at) VALUES(1, 'child', '{}', '{}', 1, 1)",
                **{f"earlier {column}": f"UPDATE earlier_checkpoints SET {column}={value}" for column, value in (
                    ("id", 9), ("agent", "'sibling'"), ("continuity_state", "'{}'"), ("step", "NULL"),
                    ("plan", "'{}'"), ("disclosure_hash", "'x'"), ("saved_at", 1), ("kept_at", 1))},
            }.items():
                with self.subTest(how=how, name=name), self.assertRaises(sqlite3.IntegrityError):
                    self.sql(query)
            self.assertEqual((self.state(), self.sql("SELECT * FROM earlier_checkpoints")), before)

    def test_the_ledger_needs_the_very_same_state_kept_first(self):
        """Something else kept beside it, or the same state of another agent, does not count."""
        self.family()
        columns = "agent, step, plan, disclosure_hash, continuity_state, third_party_data, saved_at"
        for name, change in {
            "agent": "'sibling', step, plan, disclosure_hash, continuity_state",
            "step": "agent, step + 1, plan, disclosure_hash, continuity_state",
            "plan": "agent, step, '{}', disclosure_hash, continuity_state",
            "disclosure": "agent, step, plan, 'x', continuity_state",
            "state": "agent, step, plan, disclosure_hash, '{}'",
        }.items():
            self.sql(f"INSERT INTO earlier_checkpoints({columns}, kept_at) "
                     f"SELECT {change}, third_party_data, saved_at, 1 FROM checkpoints WHERE agent='child'")
            with self.subTest(name=name), self.assertRaises(sqlite3.IntegrityError):
                self.sql(v056.WIPES["update"])
        self.assertIn("a promise", self.state()[0][4])

    def test_the_ledger_allows_only_one_even_if_the_final_save_is_the_same(self):
        self.final(self.family(), MEMORIES)                        # so the latest save is also kept beside
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql(v056.WIPES["update"])

    # --- 4. Upgrading from v0.5.6 -----------------------------------------------------------------------

    def test_an_agent_that_stopped_before_the_upgrade_can_still_get_one(self):
        for how in STOPS:
            with self.subTest(how=how):
                rt = self.family(how, name=f"old-{how}")
                before, digest = self.state(), rt.checkpoint_digest("child")
                with closing(sqlite3.connect(self.path)) as db, db:
                    unlock(db)
                    db.execute("DROP TABLE earlier_checkpoints")
                    db.execute("ALTER TABLE agents DROP COLUMN final_saved")
                    db.execute("UPDATE ledger_meta SET value='0.5.6'")
                rt = self.runtime()
                self.assertEqual(self.sql("SELECT value FROM ledger_meta"), [(LEDGER_VERSION,)])
                self.assertEqual((self.state(), rt.checkpoint_digest("child")), (before, digest))
                self.final(rt)
                self.assertEqual(self.states(rt), [MEMORIES, LATER])

    def test_v056_is_locked_out(self):
        self.runtime()
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE ledger_meta SET value='0.5.6' WHERE key='ledger_version'")


if __name__ == "__main__":
    unittest.main()
