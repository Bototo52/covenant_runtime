"""Probe 2: solo child order continuing an overdue cut on leaf2:d also hits ceiling 1/2 on loss L.
Unpatched v0.22 records ('L', ('leaf1', 'a')): 1/2 before overdue_cuts rejects ord_c_34, blocking ord_r_4 in round 4.
"""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.coupling import HolonTree, ContinuityException
from stage_f.holon import Holon, NodeRoundInput, SHORTAGES
from tests.stage_f_fixtures import commons, person, recognize


def pv(a, b):
    return (PanelVote(a, True), PanelVote(b, True))


def auth(*panels):
    return {v.member_id for p in panels for v in p}


def run():
    l1, l2 = Holon("leaf1"), Holon("leaf2")
    child = Holon("child", (l1, l2), commons(100, flow=3))
    root = Holon("root", (child,), commons(100, flow=4))
    t = HolonTree(root)
    x = {
        "leaf1": NodeRoundInput((person("a", 2, 0, 0),)),
        "leaf2": NodeRoundInput((person("d", 2, 0, 0), person("e", 2, 0, 0))),
        "child": NodeRoundInput(()),
        "root": NodeRoundInput((person("r0", 2, 0, 0),)),
    }
    recognize(t, x)
    r1 = t.run_round(1, x)
    c_case = next(c for c in r1.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
    r_case = next(c for c in r1.nodes["root"].open_cases if c.kind in SHORTAGES).case_id

    # Round 2: reallocation cuts leaf2:d, opening an expedited REALLOCATION_CUT due after round 2 (unreviewed).
    p_r2 = pv("OR1", "OR2")
    t.issue_panel_order("ord_c_r2", c_case,
                        {("leaf1", "a"): F(1), ("leaf2", "d"): F(3, 4), ("leaf2", "e"): F(5, 4)},
                        "shift d->e in round 2", p_r2, auth(p_r2), 2, 2)
    t.run_round(2, x)

    reg_p, am_p = pv("REG1", "REG2"), pv("CP1", "AM1")
    child_p1, child_p2 = pv("CP1", "CP2"), pv("CE1", "CE2")
    root_p1, root_p2 = pv("RP1", "RP2"), pv("RE1", "RE2")
    app_l1_p, app_l2_p = pv("AS1", "AS2"), pv("AC1", "AC2")

    t.register_loss("L", F(1, 2), "preservation units", "loss L", ["docL2"], 3, "root", "lab1", True, reg_p, auth(reg_p))
    t.amend_loss_ceiling("L", F(2), "raise ceiling for round 4", am_p, auth(am_p), round_num=4)
    t.approve_effect("L", "leaf1", {("leaf1", "a"): F(1)}, "approved l1", "lab_l1", True, app_l1_p, auth(app_l1_p), 3, 5)
    t.approve_effect("L", "leaf2", {("leaf2", "d"): F(1)}, "approved l2", "lab_l2", True, app_l2_p, auth(app_l2_p), 3, 5)

    # New child order (rounds 3..4, effective ceiling 1/2) continues overdue cut on leaf2:d AND cuts leaf1:a.
    t.issue_panel_order(
        "ord_c_34", c_case,
        {("leaf1", "a"): F(3, 4), ("leaf2", "d"): F(3, 4), ("leaf2", "e"): F(1)},
        "hold a and d", child_p1, auth(child_p1), 3, 4,
        ContinuityException(F(1, 2), "child hold", "docL2", "lab_c2", True, True, child_p2, auth(child_p2), loss_id="L"),
    )
    # Root order (round 4, effective ceiling 2) withholds only leaf1:a and does not touch overdue leaf2:d.
    t.issue_panel_order(
        "ord_r_4", r_case,
        {("leaf1", "a"): F(1, 2), ("leaf2", "d"): F(1), ("leaf2", "e"): F(1), ("root", "r0"): F(1)},
        "hold a only", root_p1, auth(root_p1), 4, 4,
        ContinuityException(F(2), "root hold a", "docL2", "lab_r2", True, True, root_p2, auth(root_p2), loss_id="L"),
    )
    t.run_round(3, x)
    r4 = t.run_round(4, x)
    print("Round 4 child aside:", r4.nodes["child"].panel_order_set_aside)
    print("Round 4 root applied:", r4.nodes["root"].panel_order_applied,
          "aside:", r4.nodes["root"].panel_order_set_aside, "leaf1:a =", r4.award("leaf1", "a").preservation)
    assert "overdue" in (r4.nodes["child"].panel_order_set_aside or ""), "child should fail on overdue cut first"
    assert r4.nodes["root"].panel_order_applied == "ord_r_4", "overdue child order blocked root on leaf1:a"
    assert r4.award("leaf1", "a").preservation == F(1, 2)
    assert not t.problems(t.checkpoint())


if __name__ == "__main__":
    run()