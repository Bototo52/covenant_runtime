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


def run():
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
    t.issue_panel_order(
        "ord_mid", m_case,
        {("sub1", "a"): F(1, 2), ("sub1", "b"): F(3, 2), ("mid_parent", "c"): F(1, 2), ("mid_parent", "r0"): F(1)},
        "transfer A->B, hold C", mid_p1, auth(mid_p1), 3, 3,
        ContinuityException(F(2), "mid hold C", "docL", "lab_r", True, True, mid_p2, auth(mid_p2), loss_id="L"),
    )

    t.run_round(2, x)
    r3 = t.run_round(3, x)
    det = r3.nodes["sib"].record.payload["causal_review"][0]["determination"][0]
    print("ord_child aside:", r3.nodes["child"].panel_order_set_aside)
    print("ord_mid applied:", r3.nodes["mid_parent"].panel_order_applied,
          "aside:", r3.nodes["mid_parent"].panel_order_set_aside)
    print("sib examined:", det["examined"])
    assert r3.nodes["mid_parent"].panel_order_applied == "ord_mid", (
        f"ord_mid was admitted to examined={det['examined']} yet rejected: {r3.nodes['mid_parent'].panel_order_set_aside}"
    )
    assert r3.award("mid_parent", "c").preservation == F(1, 2)
    assert r3.award("sub1", "a").preservation == F(1, 2)
    assert r3.award("sub1", "b").preservation == F(3, 2)
    assert not t.problems(t.checkpoint())


if __name__ == "__main__":
    run()