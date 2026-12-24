"""Amendment 5 §2 accounting grid: a parent's ordinary order above a child's exception.

The setup is the one in tests/stage_f_v019_checks.ParentReassignment: A (holder) and B (receiver) each need 2 and
normally receive 3/4 from a root that can supply 3/2. A's exception asks `hold` for holder against loss L. The root's
ordinary order asks `h` for holder and `r` for receiver. For every combination the round must satisfy:

  1. supply kept back at A equals the root's actual non-extraction (3/2 less what it pays out);
  2. holder's cut (3/4 less what holder gets) equals the parent's reallocation cut plus the exception's cost,
     so each unit of deprivation is accounted for once, and none is left unaccounted;
  3. the loss is charged exactly the exception's cost.

Usage: PYTHONPATH=<release> python3 -B probe_option_a.py [out.csv]
"""
from fractions import Fraction as F
import csv
import sys

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES
from tests.stage_f_fixtures import APPEAL_VOTES, PANEL, REVIEW_PANEL, VOTES, backed, commons, family, got, person, with_shock

PARENT = tuple(PanelVote(n, True) for n in ("X1", "X2"))
ROSTER = PANEL | REVIEW_PANEL | {"X1", "X2"}
EIGHTHS = [F(i, 8) for i in range(0, 9)]


def run(hold, h, r):
    people = {"A": (person("holder", 2, 0, 0),), "B": (person("receiver", 2, 0, 0),)}
    t, x = family(commons(20 + F(3, 2)), people, {n: commons(21) for n in people})
    data = with_shock(x, "root", F(3, 2) - F(15, 4))
    for n in people:
        data = with_shock(data, n, F(3, 4) - (21 - F(3, 4)) * F(3, 16))
    opening = t.run_round(1, data)
    cases = {n: next(c.case_id for c in opening.nodes[n].open_cases if c.kind in SHORTAGES) for n in ("A", "root")}
    if hold is not None:
        e = ContinuityException(F(5), "prevent greater loss", "winter", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="L")
        t.issue_panel_order("hold", cases["A"], {("A", "holder"): hold}, "preservation", VOTES, PANEL, 2, 2,
                            backed(t, e, "A"))
    if h is not None:
        t.issue_panel_order("parent", cases["root"], {("A", "holder"): h, ("B", "receiver"): r}, "priority",
                            PARENT, ROSTER, 2, 2)
    rep = t.run_round(2, x)
    a = rep.nodes["A"]
    holder, receiver = got(rep, "A", "B")
    realloc = sum((amt for e, amt, _ in a.reallocation_cuts if e == "holder"), F(0))
    row = dict(hold=hold, h=h, r=r, holder=holder, receiver=receiver,
               extraction=rep.nodes["root"].flow.step.extraction, kept_back=a.kept_back,
               exception_cost=a.exception_cost, loss=t.loss_usage("L") if hold is not None else F(0), realloc=realloc,
               applied="+".join(n for n in ("A", "root") if rep.nodes[n].panel_order_applied) or "-",
               problems=len(t.problems(t.checkpoint())))
    bad = []
    if row["kept_back"] != F(3, 2) - row["extraction"]:
        bad.append("kept back differs from non-extraction")
    if F(3, 4) - holder != realloc + row["exception_cost"]:
        bad.append("holder's cut not accounted once")
    if row["loss"] != row["exception_cost"]:
        bad.append("loss charge differs from exception cost")
    if row["problems"]:
        bad.append("ledger problems")
    row["bad"] = "; ".join(bad)
    return row


def main(path=None):
    rows = []
    for hold in [F(1, 4), F(3, 8), F(1, 2), F(5, 8)]:
        for h in EIGHTHS:
            for r in EIGHTHS:
                if h + r > F(3, 2) or r < F(3, 4):
                    continue
                rows.append(run(hold, h, r))
    applied = [x for x in rows if x["applied"] == "A+root"]
    bad = [x for x in applied if x["bad"]]
    print(f"{len(rows)} settings, {len(applied)} with both orders applied, {len(bad)} with an accounting mismatch")
    for x in bad[:12]:
        print("  ", {k: str(v) for k, v in x.items()})
    if path:
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows({k: str(v) for k, v in x.items()} for x in rows)
    return bad


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1] if len(sys.argv) > 1 else None) else 0)
