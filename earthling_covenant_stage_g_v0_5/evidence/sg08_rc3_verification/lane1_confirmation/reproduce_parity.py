"""Proof Gate 1: Exact 600-round host parity on 70@100 (certified v0.4 vs identity-mode SG08Host + run_arm)."""
from __future__ import annotations

from fractions import Fraction as F
from pathlib import Path
import sys
import tempfile

PROOF_DIR = Path(__file__).resolve().parent
if len(sys.argv) != 3 or sys.argv[1] not in {"--save-v4", "--save-sg08", "--compare-saved"}:
    raise SystemExit("Specify --save-v4, --save-sg08 or --compare-saved, then the extracted root")
root = Path(sys.argv[2]).resolve()
assert (root / "stage_g/host.py").is_file()
assert (root / "stage_g/ecology.py").exists() == (sys.argv[1] != "--save-v4")
sys.path.insert(0, str(root))

from stage_b.models import AssignmentClaim, EntityRoundInput
from stage_e.ecology import EcosystemState
from stage_f.coupling import HolonTree
from stage_f.experiments import run_arm
from stage_f.holon import Commons, Holon, NodeRoundInput
from stage_f.supply import CommonsPolicy, SupplyRule
from stage_g.host import StageGHost
from stage_g.codec import dumps, loads
from tests.stage_g_test_helpers import host_recognize


def make_pilot_tree() -> HolonTree:
    eco = EcosystemState(F(100), F(16), F(120), F(20), F(16))
    pol = CommonsPolicy(
        conservation_target=F(60),
        max_flow=F(15, 2),
        refill_per_round=F(1),
        rise_share=F(1, 4),
        partial_exception=True,
        rule=SupplyRule.STAGE_F,
    )
    return HolonTree(Holon("root", (Holon("c1"), Holon("c2")), Commons(eco, pol)))


def pilot_inputs(shock: F = F(0)) -> dict[str, NodeRoundInput]:
    e1 = EntityRoundInput("a1", "a1", F(2), F(2), (AssignmentClaim("j1", "k1", F(2), F(2)),))
    e2 = EntityRoundInput("a2", "a2", F(2), F(2), (AssignmentClaim("j2", "k2", F(2), F(2)),))
    return {
        "root": NodeRoundInput((), shock=shock),
        "c1": NodeRoundInput((e1,)),
        "c2": NodeRoundInput((e2,)),
    }


def run_600_host() -> dict:
    with tempfile.TemporaryDirectory() as td:
        db, cp = Path(td) / "h.db", Path(td) / "cp.json"
        h = StageGHost.open(make_pilot_tree, db, cp, ("J1", "J2", "J3", "J4"), ("E1", "E2"))
        host_recognize(h, pilot_inputs())

        per_round = []
        short_rounds = 0
        unmet = F(0)
        first_zero = None
        first_short = None
        r99_close = None
        r100_close = None
        for r in range(1, 601):
            sh = F(-70) if r == 100 else F(0)
            rep = h.run_round(r, pilot_inputs(sh), transaction_id=f"r{r}")
            step = rep.nodes["root"].flow.step
            assert step is not None and step.conservation_holds()
            p_paid = rep.nodes["c1"].awards["a1"].preservation + rep.nodes["c2"].awards["a2"].preservation
            o_paid = rep.nodes["c1"].awards["a1"].operating + rep.nodes["c2"].awards["a2"].operating
            s_paid = rep.nodes["c1"].awards["a1"].surplus + rep.nodes["c2"].awards["a2"].surplus
            if p_paid < F(4):
                short_rounds += 1
                unmet += (F(4) - p_paid)
                if first_short is None:
                    first_short = r
            if min(step.post_extraction_stock, step.closing_stock) == F(0) and first_zero is None:
                first_zero = r
            if r == 99:
                r99_close = step.closing_stock
            if r == 100:
                r100_close = step.closing_stock
            per_round.append((
                r,
                step.opening_stock, step.opening_reserve,
                step.extraction, step.post_extraction_stock,
                step.growth, step.realized_shock,
                step.closing_stock, step.closing_reserve,
                p_paid, o_paid, s_paid,
                h.tree.checkpoint().head_hash,
            ))
        assert h.verify_host() == []
        final_head = h.tree.checkpoint().head_hash
        final_ledger_payloads = [rec.payload for rec in h.tree.state.records["root"]]
        all_node_records = {nid: [rec.payload for rec in recs] for nid, recs in h.tree.state.records.items()}
        h.close()
        return {
            "per_round": per_round,
            "r99_close": r99_close,
            "r100_close": r100_close,
            "first_zero": first_zero,
            "first_short": first_short,
            "short_rounds": short_rounds,
            "unmet": unmet,
            "final_stock": per_round[-1][7],
            "final_reserve": per_round[-1][8],
            "final_head": final_head,
            "ledger_payloads": final_ledger_payloads,
            "all_node_records": all_node_records,
        }


def main() -> None:
    arm = run_arm("stage_f", ((100, 70),))
    print(f"[run_arm] first_zero={arm.first_zero_round} short={arm.short_rounds} unmet={arm.unmet_preservation} closing=({arm.closing_stock},{arm.closing_reserve})")
    assert arm.first_zero_round == 100 and arm.short_rounds == 496 and arm.unmet_preservation == F(1984)
    assert arm.closing_stock == F(0) and arm.closing_reserve == F(0)

    cache = PROOF_DIR / "gate1_v4_baseline.json"
    if "--save-sg08" in sys.argv:
        result = run_600_host()
        (PROOF_DIR / "gate1_sg08_candidate.json").write_text(dumps(result), encoding="utf-8")
        print("Saved SG08 trajectory", result["final_head"])
        return
    if "--save-v4" in sys.argv:
        v4 = run_600_host()
        cache.write_text(dumps(v4), encoding="utf-8")
        print(f"[v0.4 600r] r99_close={float(v4['r99_close']):.10f} unmet={v4['unmet']} total_recs={sum(len(v) for v in v4['all_node_records'].values())} head={v4['final_head']}")
        return

    v4 = loads(cache.read_text(encoding="utf-8"))
    sg = loads((PROOF_DIR / "gate1_sg08_candidate.json").read_text(encoding="utf-8"))
    assert len(v4["per_round"]) == len(sg["per_round"]) == 600
    assert v4["per_round"] == sg["per_round"], "600-round host trajectory mismatch!"
    assert v4["final_head"] == sg["final_head"], "Root head hash mismatch!"
    assert v4["ledger_payloads"] == sg["ledger_payloads"], "Stage F root ledger payloads mismatch!"
    assert v4["all_node_records"] == sg["all_node_records"], "All-node Stage F ledger payloads mismatch!"

    assert dumps(v4["all_node_records"]) == dumps(sg["all_node_records"])
    total_recs = sum(len(v) for v in sg["all_node_records"].values())
    print(f"[host 600r] r99_close={float(sg['r99_close']):.10f} (exact={sg['r99_close']})")
    print(f"[host 600r] r100_close={sg['r100_close']} first_zero={sg['first_zero']} first_short={sg['first_short']}")
    print(f"[host 600r] short_rounds={sg['short_rounds']} unmet={sg['unmet']} final=({sg['final_stock']},{sg['final_reserve']})")
    print(f"[host 600r] total_stage_f_records={total_recs} root_head={sg['final_head']}")
    assert total_recs == 1800
    assert sg["first_zero"] == 100
    assert sg["first_short"] == 105
    assert sg["short_rounds"] == 496
    assert sg["unmet"] == F(1984)
    assert sg["final_stock"] == F(0) and sg["final_reserve"] == F(0)
    print("PROOF GATE 1: PASS (600/600 rounds & 1,800/1,800 Stage F ledger records byte-identical)")


if __name__ == "__main__":
    main()
