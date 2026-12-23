"""Gate v1.3 acceptance checks: shared loss register, joint sibling debit, ceiling conflicts, and refusal clock.

Run from the package root:
    PYTHONPATH=. python3 -B -m unittest -v tests.test_gate_v13_loss_register
"""
from __future__ import annotations

from fractions import Fraction as F
import unittest

from stage_f.coupling import ContinuityException
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, PANEL, REGISTRAR_VOTES, VOTES, review_cuts, backed, commons, family, got, person, with_shock,
)
from test_review_clock import Clock  # noqa: F401  (6 refusal-clock regression checks)


def exc(loss_prevented=F(6, 5), evidence_digest="winter", loss_id=None):
    return ContinuityException(
        F(loss_prevented), "a greater loss of continuity", evidence_digest, "lab",
        True, True, APPEAL_VOTES, PANEL, loss_id=loss_id,
    )


def place_order(tree, report, node, terms, exception=None, first=2, last=2, name=None):
    case = next(
        c.case_id for c in report.nodes[node].open_cases
        if c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE)
    )
    return tree.issue_panel_order(
        name or f"order-{node}", case, {(n, n.lower()): F(v) for n, v in terms.items()},
        f"continuity in {node}", VOTES, PANEL, first, last, exception,
    )


class GateV13LossRegister(unittest.TestCase):
    def test_01_renewed_evidence_documents_share_canonical_loss_id_budget(self):
        """Different evidence digests bound to the same loss_id must stop strictly below ceiling."""
        t, x = family(commons(21), {i: (person(i.lower(), 2, 0, 0),) for i in "AB"})
        first = t.run_round(1, with_shock(x, "root", F(-11, 4)))
        t.register_loss(
            loss_id="loss-winter-2026",
            ceiling=F(6, 5),
            units="preservation_units",
            finding="Single seasonal winter deficit of 1.2",
            evidence_digests=("winter-doc-2",),
            first_round=2,
            last_round=6,
            jurisdiction="root",
            attested_by="lab",
            independent=True,
            votes=REGISTRAR_VOTES,
            authorized=PANEL,
        )
        backed(t, exc(F(6, 5), "winter-doc-2", "loss-winter-2026"), "root")    # A and B approve what they may lose
        held = []
        for rnd in (2, 3, 4):
            doc = f"winter-doc-{rnd}"
            place_order(t, first, "root", {"A": F(3, 5)},
                        exc(F(6, 5), evidence_digest=doc, loss_id="loss-winter-2026"),
                        first=rnd, last=rnd, name=f"o{rnd}")
            inputs = with_shock(x, "root", F(-129, 40))
            r = t.run_round(rnd, inputs)
            self.assertEqual(r.nodes["root"].flow.step.opening_stock, 21)
            self.assertIs(t.run_round(rnd, inputs), r)
            self.assertEqual(t.problems(t.checkpoint()), [])
            held.append(r.nodes["root"].kept_back)

        self.assertEqual(held, [F(2, 5), F(2, 5), F(0)])
        self.assertEqual(t.loss_usage("loss-winter-2026"), F(4, 5))
        self.assertEqual(t.losses["loss-winter-2026"].evidence_digests,
                         ("winter-doc-2", "winter-doc-3", "winter-doc-4"))

    def test_02_registered_digest_cannot_be_relabelled_under_new_loss_id(self):
        t, x = family(commons(21), {i: (person(i.lower(), 2, 0, 0),) for i in "AB"})
        first = t.run_round(1, with_shock(x, "root", F(-11, 4)))
        t.register_loss("L1", F(6, 5), "units", "winter loss", ("doc1",), 2, "root",
                        "lab", True, REGISTRAR_VOTES, PANEL, last_round=5)
        with self.assertRaises(ValueError):
            t.register_loss("L2", F(6, 5), "units", "duplicate", ("doc1",), 2, "root",
                            "lab", True, REGISTRAR_VOTES, PANEL)
        with self.assertRaises(ValueError):
            place_order(t, first, "root", {"A": F(3, 5)}, exc(F(6, 5), "doc1", loss_id="L2"), first=2, last=2)
        with self.assertRaises(ValueError):
            place_order(t, first, "root", {"A": F(3, 5)}, exc(F(2), "doc1", loss_id="L1"), first=2, last=2)
        with self.assertRaises(ValueError):
            place_order(t, first, "root", {"A": F(3, 5)}, exc(F(6, 5), "doc1", loss_id="L1"), first=2, last=9)

    def test_03_ceiling_amendment_is_recorded_and_never_restores_spent_capacity(self):
        t, x = family(commons(21), {i: (person(i.lower(), 2, 0, 0),) for i in "AB"})
        first = t.run_round(1, with_shock(x, "root", F(-11, 4)))
        t.register_loss("L-winter", F(6, 5), "units", "winter loss", ("doc1",), 2, "root",
                        "lab", True, REGISTRAR_VOTES, PANEL, last_round=6)
        backed(t, exc(F(6, 5), "doc1", "L-winter"), "root")
        place_order(t, first, "root", {"A": F(3, 5)}, exc(F(6, 5), "doc1", loss_id="L-winter"), first=2, last=4)

        r2 = t.run_round(2, with_shock(x, "root", F(-129, 40)))
        self.assertEqual(r2.nodes["root"].kept_back, F(2, 5))
        self.assertEqual(t.loss_usage("L-winter"), F(2, 5))

        t.amend_loss_ceiling("L-winter", F(7, 10), "updated winter forecast", FRESH_VOTES, PANEL, round_num=3)
        r3 = t.run_round(3, with_shock(x, "root", F(-11, 4)))
        self.assertEqual(r3.nodes["root"].kept_back, F(0))
        self.assertEqual(t.loss_usage("L-winter"), F(2, 5))

        t.amend_loss_ceiling("L-winter", F(1), "revised up", FRESH_VOTES, PANEL, round_num=4)
        self.assertEqual(t.loss_usage("L-winter"), F(2, 5))
        review_cuts(t)                                         # the round 2 cut, by a panel with no part in it
        r4 = t.run_round(4, with_shock(x, "root", F(-129, 40)))
        self.assertEqual(r4.nodes["root"].kept_back, F(2, 5))
        self.assertEqual(t.loss_usage("L-winter"), F(4, 5))
        self.assertEqual(len(t.losses["L-winter"].amendments), 2)
        self.assertEqual(t.problems(t.checkpoint()), [])

    def test_04_sibling_conflicting_ceilings_and_insufficient_balance_are_symmetric(self):
        """All four rows of the peer review's sibling matrix: no node-name bias, no ceiling breach."""
        def run_siblings(cap_a, cap_b, reverse=False):
            t, x = family(commons(100), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"},
                          {n: commons(21) for n in "AB"})
            first = t.run_round(1, with_shock(with_shock(x, "A", F(-11, 4)), "B", F(-11, 4)))
            self.assertEqual(got(first, "A", "B"), (1, 1))
            if cap_a == cap_b:                                 # two ceilings for one loss: nothing can be registered
                backed(t, exc(cap_a, "winter"), "A")
            for n in ("BA" if reverse else "AB"):
                place_order(t, first, n, {n: F(3, 5)}, exc(cap_a if n == "A" else cap_b, "winter"))
            r = t.run_round(2, x)
            self.assertIs(t.run_round(2, x), r)
            self.assertEqual(t.problems(t.checkpoint()), [])
            held = tuple(r.nodes[n].kept_back for n in "AB")
            asides = tuple(bool(r.nodes[n].panel_order_set_aside) for n in "AB")
            return held, asides, t

        low, high = F(7, 10), F(6, 5)
        for cap_a, cap_b, expected_held, expected_aside in (
            (low, low, (F(0), F(0)), (True, True)),
            (low, high, (F(0), F(0)), (True, True)),
            (high, low, (F(0), F(0)), (True, True)),
            (high, high, (F(2, 5), F(2, 5)), (False, False)),
        ):
            with self.subTest(cap_a=cap_a, cap_b=cap_b):
                h1, a1, t1 = run_siblings(cap_a, cap_b, reverse=False)
                h2, a2, _ = run_siblings(cap_a, cap_b, reverse=True)
                self.assertEqual(h1, expected_held)
                self.assertEqual(h2, expected_held)
                self.assertEqual(a1, expected_aside)
                self.assertEqual(a2, expected_aside)
                if expected_aside == (True, True):
                    q_kinds = {(c.node_id, c.kind) for c, _ in t1.review_queue()}
                    self.assertIn(("A", CaseKind.ORDER_SET_ASIDE), q_kinds)
                    self.assertIn(("B", CaseKind.ORDER_SET_ASIDE), q_kinds)

    def test_05_competing_siblings_under_common_parent_order_are_both_referred(self):
        """Even inside a single top-order subtree, competing siblings must not settle by node name."""
        t, x = family(commons(F(43, 2)), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"},
                      {n: commons(21) for n in "AB"})
        first = t.run_round(
            1,
            with_shock(with_shock(with_shock(x, "root", F(-9, 4)), "A", F(-11, 4)), "B", F(-11, 4)),
        )
        self.assertEqual(got(first, "A", "B"), (F(3, 4), F(3, 4)))
        place_order(t, first, "root", {"A": F(3, 4), "B": F(3, 4)})
        backed(t, exc(F(7, 10), "winter", loss_id="L-shared"), "root")
        place_order(t, first, "A", {"A": F(7, 20)}, exc(F(7, 10), "winter", loss_id="L-shared"))
        place_order(t, first, "B", {"B": F(7, 20)}, exc(F(7, 10), "winter", loss_id="L-shared"))
        r = t.run_round(2, x)
        self.assertEqual((r.nodes["A"].kept_back, r.nodes["B"].kept_back), (F(0), F(0)))
        self.assertEqual(got(r, "A", "B"), (F(3, 4), F(3, 4)))
        self.assertIsNotNone(r.nodes["A"].panel_order_set_aside)
        self.assertIsNotNone(r.nodes["B"].panel_order_set_aside)
        self.assertEqual(t.loss_usage("L-shared"), F(0))

    def test_06_loss_registration_and_amendment_bind_into_root_checkpoint(self):
        def make_tree():
            t, x = family(commons(21), {i: (person(i.lower(), 2, 0, 0),) for i in "AB"})
            t.run_round(1, with_shock(x, "root", F(-11, 4)))
            return t, x

        t_plain, x = make_tree()
        t_reg, _ = make_tree()
        t_reg.register_loss("L1", F(6, 5), "units", "winter", ("d1",), 2, "root",
                            "lab", True, REGISTRAR_VOTES, PANEL)
        t_plain.run_round(2, x)
        t_reg.run_round(2, x)
        self.assertNotEqual(t_plain.checkpoint().head_hash, t_reg.checkpoint().head_hash)

        t_amend, _ = make_tree()
        t_amend.register_loss("L1", F(6, 5), "units", "winter", ("d1",), 2, "root",
                              "lab", True, REGISTRAR_VOTES, PANEL)
        t_amend.amend_loss_ceiling("L1", F(3, 2), "reassessed", APPEAL_VOTES, PANEL)
        t_amend.run_round(2, x)
        self.assertNotEqual(t_reg.checkpoint().head_hash, t_amend.checkpoint().head_hash)

    def test_07_cross_jurisdiction_exception_never_diminishes_sibling_continuity(self):
        """An exception granted in A confers no authority to diminish protected continuity in B."""
        t, x = family(commons(100), {n: (person(n.lower(), 2, 0, 0),) for n in "AB"},
                      {n: commons(21) for n in "AB"})
        first = t.run_round(1, with_shock(with_shock(x, "A", F(-11, 4)), "B", F(-11, 4)))
        place_order(t, first, "A", {"A": F(3, 5)}, backed(t, exc(F(6, 5), "doc-a", loss_id="L-A"), "A"))
        r = t.run_round(2, x)
        self.assertEqual(got(r, "A", "B"), (F(3, 5), F(1)))
        self.assertEqual((r.nodes["A"].kept_back, r.nodes["B"].kept_back), (F(2, 5), F(0)))
        self.assertEqual(r.award("B", "b").preservation, F(1))
        case_a = first.nodes["A"].open_cases[0].case_id
        with self.assertRaises(ValueError):
            t.issue_panel_order("bad-cross", case_a, {("A", "a"): F(3, 5), ("B", "b"): F(0)},
                                "cross-border", VOTES, PANEL, 3, 3, exc(F(6, 5), "doc-a2", loss_id="L-A"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
