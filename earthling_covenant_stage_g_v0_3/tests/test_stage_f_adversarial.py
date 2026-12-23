"""Stage F adversarial checks. No planted faults are switched on anywhere in this file."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction as F
import hashlib
from pathlib import Path
import random
import unittest

from stage_b.allocation import allocate_round
from stage_b.models import NeedClass
from stage_b.verification import PanelVote, VerifierProfile
from stage_e.capacity_controller import ControllerPolicy
from stage_e.ecology import EcosystemState
from stage_e.stage_bcde_bridge import StageEBridge
from stage_f.coupling import HolonTree, preservation_fill, proportional_fill
from stage_f.experiments import ARMS, budget_feedback, run_arm
from stage_f.holon import CaseKind, Commons, Holon, NodeRoundInput, new_governance
from stage_f.ledger import LedgerRecord, RootCheckpoint, _hash
from stage_f.recognition import RecognitionStatus, SharedAuthority, SharedClaim
from stage_f.supply import CommonsPolicy, Source, SupplyRule, largest_harvest_with_rise, plan_supply
from tests.stage_f_fixtures import (
    PANEL, REVIEW_VOTES, REVIEWERS, VOTES, commons, evidence, family, got, person, recognize, with_shock,
)

ROOT = Path(__file__).resolve().parent.parent


def random_tree(rng, extra_wrapper=False, shuffle=False):
    """Two or three tiers, some middle holons with a commons, some without, entities anywhere."""
    leaf = lambda i: Holon(i, commons=commons(rng.choice([22, 40, 62, 66, 100]), rng.choice([0, 2]), 4)
                           if rng.random() < .7 else None)
    groups = []
    for g in range(rng.randint(2, 3)):
        kids = [leaf(f"g{g}l{n}") for n in range(rng.randint(1, 3))]
        if shuffle:
            rng.shuffle(kids)
        groups.append(Holon(f"g{g}", tuple(kids), commons(rng.choice([25, 63, 100]), 1, 4) if rng.random() < .5 else None))
    top = tuple(groups)
    if extra_wrapper:
        top = (Holon("wrap", top),)
    return Holon("root", top, commons(rng.choice([21, 25, 45, 62, 100]), rng.choice([0, 3]), 8, flow=F(15, 2)))


def random_people(rng, tree, indivisible=True):
    out = {}
    for i in tree.topology.order:
        n = rng.choice([0, 1, 1, 2]) if i != "wrap" else 0
        out[i] = NodeRoundInput(tuple(
            person(f"{i}e{j}", F(rng.randint(0, 6), 2), F(rng.randint(0, 4), 2), F(rng.randint(0, 4), 2),
                   indivisible and rng.random() < .25) for j in range(n)))
    return out


class KernelIsUntouched(unittest.TestCase):
    def test_every_stage_a_to_e_file_matches_the_v0_3_manifest(self):
        lines = (ROOT / "evidence" / "stage_e_v0_3_SHA256SUMS.txt").read_text().splitlines()
        self.assertEqual(len(lines), 36)
        for line in lines:
            digest, name = line.split("  ", 1)
            name = {"README.md": "README_STAGE_E.md"}.get(name, name)   # renamed here, contents unchanged
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest, name)

    def test_a_single_holon_under_stage_e_rules_is_stage_e(self):
        rounds = 0
        for seed in range(12):
            rng = random.Random(seed)
            start = EcosystemState(F(rng.randint(15, 110)), F(rng.randint(0, 8)), F(120), F(20), F(16))
            bridge = StageEBridge(new_governance(), start, ControllerPolicy(F(60), F(15, 2)))
            tree = HolonTree(Holon("only", (), Commons(start, CommonsPolicy(F(60), F(15, 2), rule=SupplyRule.STAGE_E))))
            for r in range(1, 61):
                people = tuple(person(c, F(rng.randint(0, 8), 2), F(rng.randint(0, 6), 2), F(rng.randint(0, 6), 2),
                                      rng.random() < .3) for c in "ABC")
                shock = F(rng.choice([0, 0, 0, 5, -12, -40]))
                theirs = bridge.run_round(r, people, requested_shock=shock)
                ours = tree.run_round(r, {"only": NodeRoundInput(people, shock=shock)})
                self.assertEqual({i: a.total for i, a in ours.nodes["only"].awards.items()},
                                 dict(theirs.allocation.allocations), (seed, r))
                self.assertEqual(tree.state.nodes["only"].commons, bridge.eco_state)
                self.assertEqual({i: a.preservation_gap for i, a in ours.nodes["only"].awards.items()},
                                 dict(theirs.allocation.preservation_gaps))
                rounds += 1
        self.assertEqual(rounds, 720)


class AllocationAcrossTheTree(unittest.TestCase):
    def test_random_trees_meet_the_definition_of_fair_priority(self):
        """Checks the result, not the algorithm: limits, priority, and the bottleneck test for fairness."""
        short_rounds = 0
        for seed in range(150):
            rng = random.Random(seed)
            tree = HolonTree(random_tree(rng))
            x = random_people(rng, tree)
            recognize(tree, x)
            t = tree.topology
            for r in range(1, 4):
                rep = tree.run_round(r, with_shock(x, "root", rng.choice([0, -20])))
                asks = {(i, e.entity_id): e for i in t.order for e in x[i].entities}
                paid = {k: rep.award(*k) for k in asks}
                pools = [n for n in t.order if t.nodes[n].commons]
                inside = {n: [k for k in asks if k[0] in t.subtree[n]] for n in pools}
                full = {}
                for n in pools:
                    flow = rep.nodes[n].flow
                    p = sum(paid[k].preservation for k in inside[n])
                    rest = sum(paid[k].operating + paid[k].surplus for k in inside[n])
                    self.assertEqual(flow.step.delivered_consumption, p + rest)
                    self.assertLessEqual(p, flow.plan.preservation_capacity)
                    if rest:
                        self.assertLessEqual(p + rest + flow.refill, flow.plan.ordinary)
                        self.assertEqual(p, flow.plan.preservation_demand)
                    full[n] = p == flow.plan.preservation_capacity
                for k, e in asks.items():
                    if paid[k].preservation < e.preservation_cost and not e.preservation_indivisible:
                        short_rounds += 1
                        share = paid[k].preservation / e.preservation_cost
                        mine = [n for n in pools if k in inside[n] and full[n]]
                        self.assertTrue(any(all(
                            asks[j].preservation_cost == 0 or asks[j].preservation_indivisible
                            or paid[j].preservation / asks[j].preservation_cost <= share for j in inside[n])
                            for n in mine), (seed, r, k))
                        self.assertEqual(paid[k].operating + paid[k].surplus, 0)
                    if e.preservation_indivisible:
                        self.assertIn(paid[k].preservation, (0, e.preservation_cost))
            self.assertEqual(tree.problems(tree.checkpoint()), [], seed)
        self.assertGreater(short_rounds, 200)

    def test_one_binding_limit_is_exactly_stage_b(self):
        for seed in range(200):
            rng = random.Random(seed)
            people = [person(f"e{n}", F(rng.randint(1, 9), 3), 0, 0) for n in range(5)]
            supply = F(rng.randint(0, 30), 3)
            asks = {("n", e.entity_id): e.preservation_cost for e in people}
            ours = proportional_fill(asks, [(list(asks), supply)])
            theirs = allocate_round(supply, people).allocations
            self.assertEqual({k[1]: v for k, v in ours.items()}, dict(theirs))

    def test_a_transparent_holon_anywhere_changes_no_award(self):
        for seed in range(60):
            results = []
            for wrapped in (False, True):
                tree = HolonTree(random_tree(random.Random(seed), wrapped))
                x = random_people(random.Random(seed + 999), HolonTree(random_tree(random.Random(seed))))
                recognize(tree, x)
                for r in range(1, 4):
                    rep = tree.run_round(r, x)
                results.append({(i, e): a for i, n in rep.nodes.items() for e, a in n.awards.items()})
            self.assertEqual(*results, seed)

    def test_filing_order_changes_nothing_not_even_the_ledger(self):
        for seed in range(20):
            heads = []
            for shuffle in (False, True):
                base = random_tree(random.Random(seed))
                kids = list(base.children)
                if shuffle:
                    kids.reverse()
                tree = HolonTree(Holon("root", tuple(kids), base.commons))
                x = random_people(random.Random(seed), tree)
                if shuffle:
                    x = {i: replace(v, entities=v.entities[::-1]) for i, v in reversed(list(x.items()))}
                recognize(tree, dict(sorted(x.items())))
                tree.run_round(1, x)
                heads.append([(n.node_id, dict(n.awards)) for n in tree.state.report.nodes.values()])
                heads.append(tree.state.input_digest)
            self.assertEqual(heads[0], heads[2])
            self.assertEqual(heads[1], heads[3])


class SupplyRules(unittest.TestCase):
    def test_rule_a_is_the_largest_lawful_harvest(self):
        """Compare with a fine grid search that knows nothing about the closed form."""
        pol = CommonsPolicy(F(60), F(15, 2))
        for s in [F(n, 4) for n in range(80, 240, 7)]:
            for need in (F(1), F(4), F(6), F(15, 2)):
                eco = EcosystemState(s, F(0), F(120), F(20), F(0))
                best = largest_harvest_with_rise(eco, pol, need, need / 4)
                def lawful(h):
                    x = s - h
                    g = (3*x if x <= 30 else x + 60 if x <= 60 else 180 - x if x <= 90 else 3*(120 - x)) / 16
                    return h <= F(15, 2) and x >= 20 and g - h >= need / 4
                self.assertTrue(best == 0 or lawful(best), (s, need))
                step = need / 400
                for n in range(1, 401):
                    if n * step > best:
                        self.assertFalse(lawful(n * step), (s, need, best, n * step))

    def test_no_authorized_harvest_ever_crosses_the_floor(self):
        rng = random.Random(7)
        for _ in range(4000):
            k = F(rng.randint(40, 240))
            floor = k * F(rng.randint(0, 40), 100)
            eco = EcosystemState(k * F(rng.randint(0, 100), 100), F(rng.randint(0, 9)), k, floor, F(9))
            pol = CommonsPolicy(max(floor, k / 2), k / 16, F(1))
            plan = plan_supply(eco, pol, F(rng.randint(0, 60), 4))
            self.assertGreaterEqual(eco.stock - plan.ordinary - plan.exception, min(eco.stock, floor))
            self.assertLessEqual(plan.ordinary + plan.exception, pol.max_flow)
            self.assertLessEqual(plan.preservation_capacity,
                                 max(plan.ordinary, plan.preservation_demand))

    def test_reserve_is_spent_before_exceptional_harvest_even_when_the_parent_runs_short(self):
        """The middle commons plans 2 from reserve and 2 live, then the root can only cover 3 of the 4."""
        leaf = Holon("leaf")
        tree = HolonTree(Holon("root", (Holon("mid", (leaf,), commons(50, 2, 4)),), commons(20, 3, 4)))
        x = {"leaf": NodeRoundInput((person("e", 4, 0, 0),))}
        recognize(tree, x)
        rep = tree.run_round(1, x)
        mid = rep.nodes["mid"].flow
        self.assertEqual((mid.plan.reserve_draw, mid.plan.exception), (2, 2))
        self.assertEqual(rep.award("leaf", "e").preservation, 3)
        self.assertEqual((mid.step.reserve_draw, mid.step.extraction), (2, 1))

    def test_rule_a_supplies_something_at_every_stock_above_the_floor(self):
        pol = CommonsPolicy(F(60), F(15, 2))
        for s in [F(n, 10) for n in range(201, 600, 3)]:
            eco = EcosystemState(s, F(0), F(120), F(20), F(0))
            beyond = {plan_supply(eco, pol, F(n)).preservation_capacity for n in (8, 12, 20, 60, 500)}
            self.assertEqual(len(beyond), 1, s)                # need above the maximum flow no longer matters
            for need in (F(1, 2), F(4), F(7), F(15, 2), F(500)):
                self.assertGreater(plan_supply(eco, pol, need).preservation_capacity, 0, (s, need))

    def test_known_limit_supply_still_dips_as_need_nears_the_maximum_flow(self):
        """Documented, not fixed by v1.1: below the maximum flow, a larger need still asks for a larger rise."""
        pol = CommonsPolicy(F(60), F(15, 2))
        eco = EcosystemState(F(25), F(0), F(120), F(20), F(0))
        supply = [plan_supply(eco, pol, F(n)).preservation_capacity for n in (4, 6, F(15, 2), 20)]
        self.assertEqual(supply, [F(59, 19), F(51, 19), F(45, 19), F(45, 19)])

    def test_engine_and_shared_stock_runner_agree_for_600_rounds(self):
        schedule = ((6, 52), (26, 44))
        for arm in ("stage_f", "stage_e", "reserve_last"):
            start = Commons(EcosystemState(F(100), F(16), F(120), F(20), F(16)), ARMS[arm])
            tree, x = family(start, {"A": (person("a"),), "B": (person("b"),)})
            unmet = agency = F(0)
            low = F(100)
            for r in range(1, 601):
                rep = tree.run_round(r, with_shock(x, "root", -dict(schedule).get(r, 0)))
                unmet += sum(a.preservation_gap for n in rep.nodes.values() for a in n.awards.values())
                agency += sum(a.operating + a.surplus for n in rep.nodes.values() for a in n.awards.values())
                st = rep.nodes["root"].flow.step
                low = min(low, st.post_extraction_stock, st.closing_stock)
            o = run_arm(arm, schedule)
            end = tree.state.nodes["root"].commons
            self.assertEqual((unmet, agency, low, end.stock, end.reserve),
                             (o.unmet_preservation, o.agency_service, o.minimum_stock, o.closing_stock, o.closing_reserve))
            self.assertEqual(tree.problems(tree.checkpoint()), [])


class PanelsAndRecognition(unittest.TestCase):
    def short_tree(self):
        tree, x = family(commons(20, 3, 16), {"A": (person("a", 2, 0, 0),), "B": (person("b", 2, 0, 0),)})
        tree.run_round(1, with_shock(x, "root", -5))
        return tree, x, tree.state.nodes["root"].open_cases[0].case_id

    def test_a_panel_can_redivide_later_rounds_but_not_the_past_or_the_limit(self):
        tree, x, case = self.short_tree()
        give = lambda a, b: {("A", "a"): F(a), ("B", "b"): F(b)}
        with self.assertRaises(ValueError):
            tree.issue_panel_order("o", case, give(1, 0), "reasons", VOTES, PANEL, 1, 3)
        with self.assertRaises(ValueError):
            tree.issue_panel_order("o", case, give(1, 0), "  ", VOTES, PANEL, 5, 6)
        with self.assertRaises(PermissionError):
            tree.issue_panel_order("o", case, give(1, 0), "reasons", VOTES[:1], PANEL, 5, 6)
        with self.assertRaises(PermissionError):                # a claimant cannot sit on its own case
            tree.issue_panel_order("o", case, give(1, 0), "reasons",
                                   (PanelVote("a", True), PanelVote("P1", True)), PANEL | {"a"}, 5, 6)
        tree.issue_panel_order("o1", case, give(F(1, 4), 0), "A cannot defer", VOTES, PANEL, 2, 9)
        seen = {"applied": 0, "set aside": 0, "unneeded": 0}
        for r in range(2, 10):
            rep = tree.run_round(r, x)
            n = rep.nodes["root"]
            if n.panel_order_applied:
                seen["applied"] += 1
                a, b = got(rep, "A", "B")                      # A's 1/4 first, the rest by the automatic division
                self.assertEqual(a + b, n.flow.plan.preservation_capacity)
                self.assertGreater(a, b)
                self.assertEqual(rep.award("B", "b").preservation_gap, 2 - b)
                self.assertTrue(rep.award("B", "b").standing_intact)
            elif n.panel_order_set_aside:
                seen["set aside"] += 1
                self.assertLessEqual(sum(got(rep, "A", "B")), n.flow.plan.preservation_capacity)
            else:
                seen["unneeded"] += 1
                self.assertEqual(got(rep, "A", "B"), (2, 2))
        self.assertTrue(all(seen.values()), seen)
        self.assertEqual(tree.problems(tree.checkpoint()), [])

    def test_a_panel_cannot_order_zero_while_supply_exists(self):
        tree, x, case = self.short_tree()
        tree.issue_panel_order("o1", case, {("A", "a"): F(0), ("B", "b"): F(0)}, "none", VOTES, PANEL, 2, 9)
        for r in range(2, 8):
            rep = tree.run_round(r, x)
            if rep.nodes["root"].flow.plan.preservation_capacity > 0:
                self.assertGreater(sum(got(rep, "A", "B")), 0)

    def test_one_duty_cannot_be_claimed_by_two_children(self):
        authority = SharedAuthority("root")
        first = authority.review(("A", "a"), NeedClass.PRESERVATION, "duty", F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 1)
        second = authority.review(("B", "b"), NeedClass.PRESERVATION, "duty", F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 1)
        self.assertEqual([first.status, second.status], [RecognitionStatus.RECOGNIZED, RecognitionStatus.REFUSED])
        self.assertEqual(authority.recognized_amounts(
            "B", [SharedClaim("d", "b", "b", NeedClass.PRESERVATION, "duty", F(2))], 1), {})

    def test_conflicted_reviewers_do_not_count(self):
        tied = (VerifierProfile("R1", lineage_ids=frozenset({"A"})), VerifierProfile("R2", competitor_ids=frozenset({"a"})))
        d = SharedAuthority("root").review(("A", "a"), NeedClass.PRESERVATION, "duty", F(2), evidence(2), tied, REVIEW_VOTES, 1)
        self.assertIs(d.status, RecognitionStatus.REFUSED)

    def test_one_approval_is_not_enough(self):
        for votes in (REVIEW_VOTES[:1], REVIEW_VOTES[:1] * 2, (PanelVote("R1", True), PanelVote("R2", False))):
            d = SharedAuthority("root").review(("A", "a"), NeedClass.PRESERVATION, "duty", F(2), evidence(2),
                                               REVIEWERS, votes, 1)
            self.assertIs(d.status, RecognitionStatus.REFUSED)

    def test_every_shared_commons_on_the_way_up_must_recognize_a_claim(self):
        for refusing in ("mid", "root", None):
            tree = HolonTree(Holon("root", (Holon("mid", (Holon("leaf"),), commons()),), commons()))
            for n in ("mid", "root"):
                if n != refusing:
                    tree.topology.nodes[n].authority.review(("leaf", "e"), NeedClass.PRESERVATION, "leaf/e:preservation",
                                                            F(2), evidence(2), REVIEWERS, REVIEW_VOTES, 0)
            rep = tree.run_round(1, {"leaf": NodeRoundInput((person("e", 2, 0, 0),))})
            self.assertEqual(rep.award("leaf", "e").preservation, 0 if refusing else 2, refusing)

    def test_recognition_never_exceeds_the_evidence_or_the_claim(self):
        authority = SharedAuthority("root")
        authority.review(("A", "a"), NeedClass.PRESERVATION, "duty", F(5), evidence(3), REVIEWERS, REVIEW_VOTES, 1)
        claim = lambda n: [SharedClaim("d", "a", "a", NeedClass.PRESERVATION, "duty", F(n))]
        self.assertEqual(authority.recognized_amounts("A", claim(9), 1), {("a", None): 3})
        self.assertEqual(authority.recognized_amounts("A", claim(1), 1), {("a", None): 1})
        self.assertEqual(authority.recognized_amounts("A", claim(9), 0), {})      # not before it was decided

    def test_inflated_operating_claims_gain_no_priority(self):
        root = lambda: commons(68, flow=F(8))
        honest, x = family(root(), {"A": (person("a", 2, 3, 0),), "B": (person("b", 2, 3, 0),)})
        fair = got(honest.run_round(1, x), "A", "B")
        tree, x = family(root(), {"A": (person("a", 2, 3, 0),), "B": (person("b", 2, 3, 0),)})
        x["A"] = NodeRoundInput((person("a", 2, 30, 0),))                          # recognized for 3, now says 30
        self.assertEqual(got(tree.run_round(1, x), "A", "B"), fair)


class HistoryAndCommit(unittest.TestCase):
    def test_chronology_and_exact_retry(self):
        tree, x = family(commons(), {"A": (person("a"),), "B": (person("b"),)})
        x["root"] = NodeRoundInput()
        with self.assertRaises(ValueError):
            tree.run_round(2, x)
        first = tree.run_round(1, x)
        after = tree.state.digest()
        self.assertIs(tree.run_round(1, x), first)
        self.assertEqual(tree.state.digest(), after)
        for bad in (lambda: tree.run_round(1, with_shock(x, "root", -1)),
                    lambda: tree.run_round(1, {**x, "root": NodeRoundInput(requested_deposit=F(1))}),
                    lambda: tree.run_round(1, {**x, "A": NodeRoundInput((person("a", 1),))}), lambda: tree.run_round(1, x, "other-txn"),
                    lambda: tree.run_round(3, x), lambda: tree.run_round(2, {"nobody": NodeRoundInput()})):
            with self.assertRaises(ValueError):
                bad()
        self.assertEqual(tree.state.digest(), after)

    def test_every_single_field_edit_is_detected(self):
        """Edit one field at a time in every record and re-sign that record. The links must still give it away."""
        rng = random.Random(3)
        tree = HolonTree(random_tree(random.Random(11)))
        x = random_people(random.Random(11), tree)
        recognize(tree, x)
        for r in range(1, 5):
            tree.run_round(r, with_shock(x, "root", -20 if r == 2 else 0))
        anchor, clean = tree.checkpoint(), dict(tree.state.records)
        self.assertEqual(tree.problems(anchor), [])

        def edits(value):
            if isinstance(value, bool):
                return not value
            if isinstance(value, (int, F)):
                return value + 1
            if isinstance(value, str):
                return value + "x"
            if value is None:
                return "x"
            return ("x",) if not value else None

        tried = 0
        for node, chain in clean.items():
            for i, rec in enumerate(chain):
                targets = [(k,) for k in rec.payload]
                if rec.payload["commons"] is not None:
                    targets += [("commons", k) for k in rec.payload["commons"]]
                for path in targets:
                    payload = dict(rec.payload)
                    if len(path) == 2:
                        payload["commons"] = dict(payload["commons"])
                    holder = payload if len(path) == 1 else payload["commons"]
                    new = edits(holder[path[-1]])
                    if new is None:
                        continue
                    holder[path[-1]] = new
                    for resign in (False, True):
                        digest = _hash(rec.seq, rec.prev_hash, rec.round_num, rec.node_id, payload) if resign else rec.entry_hash
                        forged = LedgerRecord(rec.seq, rec.prev_hash, rec.round_num, rec.node_id, payload, digest)
                        bad = {**clean, node: chain[:i] + (forged,) + chain[i + 1:]}
                        self.assertNotEqual(tree.problems(anchor, bad), [], (node, i, path, resign))
                        tried += 1
        self.assertGreater(tried, 1500)

    def test_truncation_and_wrong_checkpoint(self):
        tree, x = family(commons(), {"A": (person("a"),), "B": (person("b"),)})
        for r in range(1, 4):
            tree.run_round(r, x)
        anchor = tree.checkpoint()
        self.assertNotEqual(tree.problems(anchor, {i: c[:-1] for i, c in tree.state.records.items()}), [])
        self.assertNotEqual(tree.problems(RootCheckpoint(3, "0" * 64)), [])

    def test_interruptions_across_three_tiers(self):
        class Stop(Exception):
            pass
        for seed in range(6):
            def build():
                tree = HolonTree(random_tree(random.Random(seed)))
                x = random_people(random.Random(seed), tree)
                recognize(tree, x)
                tree.run_round(1, x)
                return tree, x
            tree, x = build()
            old, points = tree.state.digest(), []
            tree.interrupt = points.append
            tree.run_round(2, with_shock(x, "root", -15))
            new = tree.state.digest()
            for k in range(len(points)):
                tree, x = build()
                seen = []
                def hook(p):
                    seen.append(p)
                    if len(seen) == k + 1:
                        raise Stop
                tree.interrupt = hook
                with self.assertRaises(Stop):
                    tree.run_round(2, with_shock(x, "root", -15))
                self.assertEqual(tree.state.digest(), new if points[k] == "after_publish" else old)
                tree.interrupt = None
                tree.run_round(2, with_shock(x, "root", -15))
                self.assertEqual(tree.state.digest(), new)

    def test_bad_input_leaves_no_trace(self):
        tree, x = family(commons(), {"A": (person("a"),), "B": (person("b"),)})
        tree.run_round(1, x)
        before = tree.state.digest()
        bad = [{**x, "A": NodeRoundInput((person("a"), person("a")))},
               {**x, "A": NodeRoundInput((person("a", -1),))},
               {**x, "root": NodeRoundInput(requested_deposit=F(-1))},
               {**x, "A": NodeRoundInput((person("a"),), (SharedClaim("d", "z", "z", NeedClass.PRESERVATION, "q", F(1)),))}]
        for y in bad:
            with self.assertRaises(ValueError):
                tree.run_round(2, y)
            self.assertEqual(tree.state.digest(), before)

    def test_topology_must_be_sound(self):
        with self.assertRaises(ValueError):
            HolonTree(Holon("root", (Holon("a"), Holon("a")), commons()))
        with self.assertRaises(ValueError):
            HolonTree(Holon("root", (Holon("a"),)))
        with self.assertRaises(ValueError):
            Holon("a/b")


class NonblockingResearch(unittest.TestCase):
    def test_sf11_budget_feedback_changes_the_next_action(self):
        self.assertEqual(budget_feedback((F(4), F(2)), F(4)), [(4, 4), (3, 3)])
        self.assertEqual(budget_feedback((F(4), F(2)), F(4), frozen=True), [(4, 4), (4, 4)])


if __name__ == "__main__":
    unittest.main()
