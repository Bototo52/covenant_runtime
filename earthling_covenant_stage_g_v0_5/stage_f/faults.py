"""Stage F planted-fault switches. Every switch is off in normal use.

While any switch is on, the engine's own invariant checks stand down so that the acceptance
suite, not an unrelated exception, has to notice the damage.
"""
from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True)
class StageFFaults:
    # SF01, SF02: shared limit
    siblings_get_own_stock_copy: bool = False
    each_child_gets_full_cap: bool = False
    omit_direct_use: bool = False
    # SF03: conservation
    count_transfer_twice: bool = False
    count_draw_twice: bool = False
    # SF04: priority and recognition
    split_by_child_before_ranking: bool = False
    accept_child_assertion: bool = False
    refuse_genuine_obligations: bool = False
    surplus_by_request_size: bool = False
    expired_surplus_still_counts: bool = False
    application_lowers_entitlement: bool = False
    recognition_follows_document: bool = False
    # SF05: preservation supply
    deposit_blocks_draw: bool = False
    erase_preservation_gap: bool = False
    deliver_zero_when_not_full: bool = False
    harvest_all_that_replaces_itself: bool = False
    rise_ignores_maximum_flow: bool = False
    report_stall_as_recovery: bool = False
    refill_from_unused_only: bool = False
    hide_standing_shortage: bool = False
    reopen_shortage_each_round: bool = False
    deliver_useless_minimum: bool = False
    rank_uncertain_as_verified: bool = False
    # SF06: telemetry
    sample_closing_stock_only: bool = False
    # SF07: isolation
    count_withheld_as_saved: bool = False
    pending_case_freezes_tree: bool = False
    restriction_leaks_to_siblings: bool = False
    # SF08: nesting
    charge_intermediate_totals: bool = False
    # SF09, SF10: ledger, commit, matched arms
    trust_stored_parent_digest: bool = False
    leave_decisions_out_of_ledger: bool = False
    publish_children_before_commit: bool = False
    redraw_shocks_per_arm: bool = False
    extra_assets_for_one_arm: bool = False
    # SF12: decisions taken together
    orders_can_cancel: bool = False
    withhold_without_exception: bool = False
    exception_skips_second_panel: bool = False
    order_outlives_its_case: bool = False

    def any(self) -> bool:
        return any(getattr(self, f.name) for f in fields(self))
