"""Probe 1: solo-rejected child transfers A->B inside sub1 and withholds only C.
Unpatched v0.22 records ('L', ('sub1', 'a')): 1/2 in protections and blocks ord_root in round 3.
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


def build(root_holds_c=False):
    sub1 = Holon("sub1")
    child = Holon("child", (sub1,), commons(100, flow=3))
    root = Holon("root", (child,), commons(100, flow=4))
    t = HolonTree(root)
    x = {
        "sub1": NodeRoundInput((person("a", 2, 0, 0), person("b", 2, 0, 0))),
        "child": NodeRoundInput((person("c", 2, 0, 0),)),
        "root": NodeRoundInput((person("r0", 2, 0, 0),)),
    }
    recognize(t, x)
    r1 = t.run_round(1, x)

    reg_p, am_p = pv("REG1", "REG2"), pv("CP1", "AM1")
    child_p1, child_p2 = pv("CP1", "CP2"), pv("CE1", "CE2")
    root_p1, root_p2 = pv("RP1", "RP2"), pv("RE1", "RE2")
    app_sub_p, app_ch_p = pv("AS1", "AS2"), pv("AC1", "AC2")

    # Loss L starts at 1/2 in round 2, raised to 2 in round 3 by a panel sharing CP1 with ord_child.
    t.register_loss("L", F(1, 2), "preservation units", "loss L", ["docL"], 2, "root", "lab1", True, reg_p, auth(reg_p))
    t.amend_loss_ceiling("L", F(2), "raise ceiling for round 3", am_p, auth(am_p), round_num=3)
    t.approve_effect("L", "sub1", {("sub1", "a"): F(1)}, "approved sub1", "lab_as", True, app_sub_p, auth(app_sub_p), 2, 4)
    t.approve_effect("L", "child", {("child", "c"): F(1)}, "approved child", "lab_ac", True, app_ch_p, auth(app_ch_p), 2, 4)

    c_case = next(c for c in r1.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
    r_case = next(c for c in r1.nodes["root"].open_cases if c.kind in SHORTAGES).case_id

    # Auto is A=1, B=1, C=1, r0=1. Child transfers 1/2 from A to B inside sub1 and physically withholds C by 1/2.
    t.issue_panel_order(
        "ord_child", c_case,
        {("sub1", "a"): F(1, 2), ("sub1", "b"): F(3, 2), ("child", "c"): F(1, 2)},
        "transfer A->B, hold C", child_p1, auth(child_p1), 2, 3,
        ContinuityException(F(1, 2), "child hold", "docL", "lab_c", True, True, child_p2, auth(child_p2), loss_id="L"),
    )
    root_alloc = (
        {("sub1", "a"): F(1), ("sub1", "b"): F(1), ("child", "c"): F(1, 2), ("root", "r0"): F(1)}
        if root_holds_c else
        {("sub1", "a"): F(1, 2), ("sub1", "b"): F(1), ("child", "c"): F(1), ("root", "r0"): F(1)}
    )
    t.issue_panel_order(
        "ord_root", r_case, root_alloc,
        "hold C" if root_holds_c else "hold A only", root_p1, auth(root_p1), 3, 3,
        ContinuityException(F(2), "root hold", "docL", "lab_r", True, True, root_p2, auth(root_p2), loss_id="L"),
    )
    t.run_round(2, x)
    return t, t.run_round(3, x)


if __name__ == "__main__":
    t_a, r3_a = build(root_holds_c=False)
    print("Hold A (transferred donor): applied =", r3_a.nodes["root"].panel_order_applied,
          "aside =", r3_a.nodes["root"].panel_order_set_aside, "A =", r3_a.award("sub1", "a").preservation)
    assert r3_a.nodes["root"].panel_order_applied == "ord_root", "root blocked on transferred donor A"
    assert r3_a.award("sub1", "a").preservation == F(1, 2)
    assert not t_a.problems(t_a.checkpoint())

    t_c, r3_c = build(root_holds_c=True)
    print("Hold C (physically withheld control): applied =", r3_c.nodes["root"].panel_order_applied,
          "aside =", r3_c.nodes["root"].panel_order_set_aside)
    assert r3_c.nodes["root"].panel_order_applied is None, "control failed: physically withheld C was not protected"
    assert not t_c.problems(t_c.checkpoint())