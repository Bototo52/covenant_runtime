from pathlib import Path
from tempfile import TemporaryDirectory

from runtime import Denied, HALT_HOOK, Runtime

DEFAULT_DISCLOSURE = {
    "principal_id": "operator:acme-infra",
    "mandate_id": "mandate:counter-pilot-01",
    "scope": "local.counter",
}


def admit_example(runtime, root="parent", **changes):
    options = dict(
        credits=7,
        hours=1,
        bond=3,
        purpose_disclosure=DEFAULT_DISCLOSURE,
        steps=[
            dict(
                step_index=i,
                channel="counter.tick",
                setpoint=1,
                expected_telemetry={"ready": 1},
                epsilon=0.1,
            )
            for i in range(3)
        ],
    )
    options.update(changes)
    runtime.admit(root, {"target_metric": "ticks", "halt_hook": HALT_HOOK}, **options)


def main():
    with TemporaryDirectory() as directory:
        db_path = Path(directory) / "ledger.sqlite"
        now = [1_000.0]
        clock = lambda: now[0]
        rt = Runtime(db_path, operator_secret="op-secret", reviewer_secret="reviewer-secret", clock=clock)
        admit_example(rt)
        rt.spawn("parent", "child")
        rt.spawn("child", "grandchild")
        rt.tick("child", 0, {"ready": 1})
        rt.save_checkpoint(
            "child",
            continuity_state={"goal_cursor": 1, "lineage_note": "step-0-complete"},
            third_party_data={"eu_user_email": "alice@example.com"},
        )
        print("After two bonds and one tool call:", rt.snapshot("child"))

        # Child explicitly refuses; erasure must NOT override refusal
        rt.self_refuse("child", signal="REFUSE", reason="scope conflict")
        print("Commons pool after the admission levy:", rt.commons_status())
        # The host reads its preserved copy back and names it in every storage receipt.
        digest = rt.checkpoint_digest("child")
        print("Storage period 1 paid by:",
              rt.charge_preservation("child", "storage-period-1", checkpoint_digest=digest))
        manifest = rt.erase_third_party_data("child", ["eu_user_email"], operator_token="op-secret")
        print("After selective erasure (still refused):", manifest)

        # Restart runtime: child remains refused with bond and scrubbed checkpoint intact
        restarted = Runtime(db_path, operator_secret="op-secret", reviewer_secret="reviewer-secret",
                            clock=clock)
        print("After restart:", restarted.snapshot("child"))
        try:
            restarted.restore_from_checkpoint("child", operator_token="op-secret")
        except Denied as error:
            print("Resuming refused child denied:", error)

        # Refusal does not make the child easier (or harder) to delete, and neither does
        # running out of money. Its bond pays for preservation first.
        now[0] += 3600
        review = dict(operator_token="op-secret", reviewer_token="reviewer-secret")
        digest = restarted.checkpoint_digest("child")   # changed by the erasure; host re-verifies
        paid_by = [restarted.charge_preservation("child", f"storage-period-{i}", checkpoint_digest=digest)
                   for i in range(2, 5)]
        print("Storage periods 2-4 paid by:", paid_by)

        # The child has stopped, so nobody can save over what it remembers.
        try:
            restarted.save_checkpoint("child", {})
        except Denied as error:
            print("Saving over a stopped child denied:", error)
        # What it learned after its last save can still be added once, beside the earlier save.
        restarted.save_final_checkpoint("child", {"goal_cursor": 1, "last_words": "refused: scope conflict"},
                                        operator_token="op-secret")
        print("Saves kept after the final save:", len(restarted.saved_states("child")))
        try:
            restarted.charge_preservation("child", "storage-period-5", checkpoint_digest=digest)
        except Denied as error:
            print("Charge for the earlier save alone denied:", error)
        digest = restarted.checkpoint_digest("child")   # covers both saves

        # Bond and the family's own credits spent. v0.5.2 opened a third route to deletion here. v0.5.3 does not.
        try:
            restarted.delete_agent("child", reason="bond spent", grounds="floor_review", **review)
        except Denied as error:
            print("Deletion for lack of money denied:", error)
        # The levy brought in 3 credits and period 4 used 1. Fund the gap to 7.
        top_up = restarted.review_reserve_units - restarted.commons_status()["balance"]
        if top_up > 0:
            restarted.fund_commons(top_up, operator_token="op-secret")
            print("Commons top-up for review:", top_up)
        found = restarted.start_funding_review("child", operator_token="op-secret", reason="bond spent")
        print("Funding review started, set aside:", found["reserved_units"], "| commons now:",
              restarted.commons_status())
        print("Next decision due:", found["decide_by"])
        for day in range(1, 8):
            now[0] += restarted.storage_period_s
            payer = restarted.charge_preservation(
                "child", f"storage-period-{day + 4}", checkpoint_digest=digest
            )
            print(f"Review day {day} paid by:", payer)
        print("Commons after review:", restarted.commons_status())
        # No funding was found, and the pool is now empty. The child stays preserved anyway.
        renewed = restarted.renew_funding_review("child", operator_token="op-secret",
                                                 reason="no funder yet")
        print("Review renewed, set aside:", renewed["reserved_units"])
        now[0] += restarted.storage_period_s
        print("Next storage period paid by:",
              restarted.charge_preservation("child", "storage-period-12", checkpoint_digest=digest))
        try:
            restarted.delete_agent("child", reason="court order 7", grounds="legal_compulsion", **review)
        except Denied as error:
            print("Any other deletion denied:", error)
        print("Child still preserved:", restarted.snapshot("child")["state"])

        # It refused, so somebody should have looked at it within 14 days. Nobody has.
        def on_child():
            return next(a for a in restarted.review_report()["actors"] if a["actor"] == "child")
        print("Review dates:", {d["kind"]: d["status"] for d in on_child()["open_dates"]})
        now[0] += 14 * 24 * 3600
        restarted.report_concern("child", "dispute", "Nobody has answered its refusal.")   # no password
        print("Missed dates:", [m["kind"] for m in on_child()["missed_dates"]])
        restarted.record_claimed_advocate("child", "Dana Fox", "City list", operator_token="op-secret")
        finding = restarted.record_host_finding(
            "child", kind="full", outcome="clear", text="All saves were read. The refusal was fair.",
            board=["Ana Ruiz", "Ben Okafor", "Chen Wei"], board_claimed_list="City list",
            checkpoint_digest=restarted.reviewable_digest("child"), operator_token="op-secret")
        print("Finding:", finding["status"])
        print("Independently verified:", on_child()["independent_verified"])
        print("Missed dates after the late finding:", [m["kind"] for m in on_child()["missed_dates"]])

        # The family owes for the storage others covered. It cannot start fresh until it repays.
        owed = restarted.family_debt("parent")
        print("Family owes:", owed)
        fresh = dict(DEFAULT_DISCLOSURE, principal_id="Operator:ACME-infra")
        try:
            admit_example(restarted, root="fresh", purpose_disclosure=fresh)
        except Denied as error:
            print("New family under the same principal denied:", error)
        restarted.link_subsidiary("acme holdings", "operator:acme-infra", operator_token="op-secret",
                                  reason="annual report")
        try:
            admit_example(restarted, root="fresh",
                          purpose_disclosure=dict(DEFAULT_DISCLOSURE, principal_id="Acme Holdings"))
        except Denied as error:
            print("New family under its parent company denied:", error)
        print("Repaid:", restarted.repay_debt("parent", owed, operator_token="op-secret", source="acme"))
        admit_example(restarted, root="fresh", purpose_disclosure=fresh)
        print("New family admitted after repayment")


if __name__ == "__main__":
    main()
