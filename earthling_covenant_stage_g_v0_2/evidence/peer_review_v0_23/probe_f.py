"""Probe F: solo-admitted ancestor transfers a protected donor and withholds another claimant.
On v0.23, ord_mid passes solo admission (appearing in sib's examined list) yet is rejected in the
joint pass because provisional _over_budget applies protections[('L', ('sub1', 'a'))] to a transfer.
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


def build(mid_holds_a=False):
    sub1 = Holon("sub1")
    child = Holon("child", (sub1,), commons(100, flow=2))
    mid_parent = Holon("mid_parent", (child,), commons(100, flow=4))
    sib = Holon("sib", (), commons(100, flow=2))
    top_root = Holon("top_root", (mid_parent, sib), commons(100, flow=10))
    t = HolonTree(top_root)
    x = {
        "sub1": NodeRoundInput((person("a", 2, 0, 0), person("b", 2, 0, 0))),
        "child": NodeRoundInput(()),
        "mid_parent": NodeRoundInput((person("c", 2, 0, 0), person("r0", 2, 0, 0))),
        "sib": NodeRoundInput((person("sx", 2, 0, 0), person("sy", 2, 0, 0))),
        "top_root": NodeRoundInput(()),
    }
    recognize(t, x)
    r1 = t.run_round(1, x)

    reg_p, am_p = pv("REG1", "REG2"), pv("CP1", "AM1")
    child_p1, child_p2 = pv("CP1", "CP2"), pv("CE1", "CE2")
    mid_p1, mid_p2 = pv("RP1", "RP2"), pv("RE1", "RE2")
    sib_p, app_sub_p = pv("SP1", "SP2"), pv("AS1", "AS2")

    t.register_loss("L", F(1, 2), "preservation units", "loss L", ["docL"], 2, "top_root", "lab1", True, reg_p, auth(reg_p))
    t.amend_loss_ceiling("L", F(2), "raise ceiling for round 3", am_p, auth(am_p), round_num=3)
    t.approve_effect("L", "sub1", {("sub1", "a"): F(1)}, "approved sub1", "lab_as", True, app_sub_p, auth(app_sub_p), 2, 4)

    c_case = next(c for c in r1.nodes["child"].open_cases if c.kind in SHORTAGES).case_id
    m_case = next(c for c in r1.nodes["mid_parent"].open_cases if c.kind in SHORTAGES).case_id
    s_case = next(c for c in r1.nodes["sib"].open_cases if c.kind in SHORTAGES).case_id

    t.issue_panel_order("ord_sib", s_case, {("sib", "sx"): F(1, 2), ("sib", "sy"): F(3, 2)},
                        "sib shift", sib_p, auth(sib_p), 3, 3)
    t.issue_panel_order(
        "ord_child", c_case, {("sub1", "a"): F(1, 2), ("sub1", "b"): F(1)},
        "hold A", child_p1, auth(child_p1), 2, 3,
        ContinuityException(F(1, 2), "child hold A", "docL", "lab_c", True, True, child_p2, auth(child_p2), loss_id="L"),
    )
    mid_alloc = (
        {("sub1", "a"): F(1, 2), ("sub1", "b"): F(1), ("mid_parent", "c"): F(1), ("mid_parent", "r0"): F(1)}
        if mid_holds_a else
        {("sub1", "a"): F(1, 2), ("sub1", "b"): F(3, 2), ("mid_parent", "c"): F(1, 2), ("mid_parent", "r0"): F(1)}
    )
    t.issue_panel_order(
        "ord_mid", m_case, mid_alloc,
        "hold A" if mid_holds_a else "transfer A->B, hold C", mid_p1, auth(mid_p1), 3, 3,
        ContinuityException(F(2), "mid hold", "docL", "lab_r", True, True, mid_p2, auth(mid_p2), loss_id="L"),
    )
    t.run_round(2, x)
    r3 = t.run_round(3, x)
    det = r3.nodes["sib"].record.payload["causal_review"][0]["determination"][0]
    return t, r3, det


if __name__ == "__main__":
    t, r3, det = build(mid_holds_a=False)
    print("Transfer A->B, hold C:", r3.nodes["mid_parent"].panel_order_applied,
          "aside =", r3.nodes["mid_parent"].panel_order_set_aside, "examined =", det["examined"])
    assert r3.nodes["mid_parent"].panel_order_applied == "ord_mid"
    assert r3.award("mid_parent", "c").preservation == F(1, 2)
    assert det["examined"] == ["ord_mid", "ord_sib"]
    assert not t.problems(t.checkpoint())

    t_c, r3_c, det_c = build(mid_holds_a=True)
    print("Physically hold A (control):", r3_c.nodes["mid_parent"].panel_order_applied,
          "aside =", r3_c.nodes["mid_parent"].panel_order_set_aside, "examined =", det_c["examined"])
    assert r3_c.nodes["mid_parent"].panel_order_applied is None
    assert det_c["examined"] == ["ord_sib"]
    assert not t_c.problems(t_c.checkpoint())