"""Stage G v0.5 planted-fault switches (SG01-SG08)."""
from __future__ import annotations

from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import Mapping, Tuple

__all__ = ["StageGFaults", "SWITCH_TO_GATE"]


@dataclass(frozen=True)
class StageGFaults:
    # SG01
    publish_child_before_root: bool = False
    skip_durable_sync: bool = False
    advance_checkpoint_before_commit: bool = False
    # SG02
    accept_mutated_retry: bool = False
    skip_boot_chain_verification: bool = False
    # SG03
    delay_exhaustion_referral_until_overdue: bool = False
    drop_overflow_referral: bool = False
    # SG04
    route_to_barred_recipient: bool = False
    skip_current_stake_check: bool = False
    treat_dispatch_as_acknowledged: bool = False
    accept_mismatched_ack_digest: bool = False
    # SG05
    reset_clock_on_referral_or_ack: bool = False
    allow_local_fallback_on_timeout: bool = False
    # SG06
    skip_handoff_authorization: bool = False
    skip_ancestor_panel_approval: bool = False
    accept_stale_handoff_approval: bool = False
    skip_preservation_recognition_check: bool = False
    drop_review_bar_on_handoff: bool = False
    enforce_bar_on_single_route_only: bool = False
    rewrite_affected_panel_order: bool = False
    drop_state_on_handoff: bool = False
    reset_clock_on_handoff: bool = False
    rewrite_referral_digest_on_handoff: bool = False
    overwrite_prior_epoch_records: bool = False
    skip_epoch_seal_link: bool = False
    accept_mutated_cross_epoch_retry: bool = False
    # SG07
    sg07_read_previous_participants_only: bool = False
    sg07_skip_effective_overlay: bool = False
    sg07_track_approving_voters_only: bool = False
    sg07_treat_unconfirmed_alternate_as_seated: bool = False
    sg07_drop_lapsed_reassessment_cap: bool = False
    sg07_keep_lapsed_viability_complement: bool = False
    sg07_auto_revive_struck_criterion: bool = False
    sg07_replay_sanction_financials_on_lapse: bool = False
    sg07_count_yes_votes_only_on_merits: bool = False
    sg07_skip_source_attestation_payload_check: bool = False
    sg07_allow_source_griefing_on_approval: bool = False
    sg07_reset_clock_on_delivery_or_skip_elapsed: bool = False
    sg07_skip_proposed_handoff_sweep: bool = False
    sg07_allow_unexplained_direct_persist: bool = False
    sg07_treat_legacy_unknown_as_clean: bool = False
    sg07_skip_audit_table_digest_check: bool = False
    sg07_clear_lapse_on_conflicted_replacement: bool = False
    sg07_single_authority_clears_all_authorities: bool = False
    sg07_skip_emergency_delivery_recheck: bool = False
    sg07_ignore_round_deadline: bool = False
    sg07_allow_invalid_emergency_interval: bool = False
    sg07_ignore_round_stop_during_grant_delivery: bool = False
    sg07_skip_clock_in_handoff_preview: bool = False
    sg07_gate_alt_round_deadline_on_open_only: bool = False
    sg07_skip_emergency_majority_delivery_recheck: bool = False
    sg07_size_emergency_from_first_record: bool = False
    sg07_ignore_emergency_beneficiary_binding: bool = False
    sg07_attribute_emergency_use_to_beneficiary_total: bool = False
    sg07_skip_emergency_scope_check_at_delivery: bool = False
    sg07_overwrite_original_ballot_on_revalidation: bool = False
    sg07_evaluate_superseded_ballot_at_delivery: bool = False
    # SG08
    sg08_nominal_step3: bool = False
    sg08_nominal_rule_a: bool = False
    sg08_skip_floor_threshold: bool = False
    sg08_global_floor_stop: bool = False
    sg08_swap_equal_commons: bool = False
    sg08_count_aid_as_growth: bool = False
    sg08_net_before_clipping: bool = False
    sg08_credit_receipt_twice: bool = False
    sg08_ignore_scope_change: bool = False
    sg08_unattested_relaxation: bool = False
    sg08_keep_conflicted_vote: bool = False
    sg08_skip_ecology_digest: bool = False
    sg08_skip_transactional_anchor_check: bool = False
    sg08_drop_failed_initial_ballot: bool = False
    sg08_reconstruct_missing_physical_ids: bool = False

    def any(self) -> bool:
        return any(getattr(self, f.name) for f in fields(self))

    def active(self) -> Tuple[str, ...]:
        return tuple(sorted(f.name for f in fields(self) if getattr(self, f.name)))

    @classmethod
    def switch_names(cls) -> Tuple[str, ...]:
        return tuple(f.name for f in fields(cls))

    @classmethod
    def only(cls, switch_name: str) -> "StageGFaults":
        valid = {f.name for f in fields(cls)}
        if switch_name not in valid:
            raise ValueError(f"unknown Stage G fault switch: {switch_name!r}")
        return cls(**{switch_name: True})


SWITCH_TO_GATE: Mapping[str, str] = MappingProxyType({
    "publish_child_before_root": "SG01",
    "skip_durable_sync": "SG01",
    "advance_checkpoint_before_commit": "SG01",
    "accept_mutated_retry": "SG02",
    "skip_boot_chain_verification": "SG02",
    "delay_exhaustion_referral_until_overdue": "SG03",
    "drop_overflow_referral": "SG03",
    "route_to_barred_recipient": "SG04",
    "skip_current_stake_check": "SG04",
    "treat_dispatch_as_acknowledged": "SG04",
    "accept_mismatched_ack_digest": "SG04",
    "reset_clock_on_referral_or_ack": "SG05",
    "allow_local_fallback_on_timeout": "SG05",
    "skip_handoff_authorization": "SG06",
    "skip_ancestor_panel_approval": "SG06",
    "accept_stale_handoff_approval": "SG06",
    "skip_preservation_recognition_check": "SG06",
    "drop_review_bar_on_handoff": "SG06",
    "enforce_bar_on_single_route_only": "SG06",
    "rewrite_affected_panel_order": "SG06",
    "drop_state_on_handoff": "SG06",
    "reset_clock_on_handoff": "SG06",
    "rewrite_referral_digest_on_handoff": "SG06",
    "overwrite_prior_epoch_records": "SG06",
    "skip_epoch_seal_link": "SG06",
    "accept_mutated_cross_epoch_retry": "SG06",
    "sg07_read_previous_participants_only": "SG07",
    "sg07_skip_effective_overlay": "SG07",
    "sg07_track_approving_voters_only": "SG07",
    "sg07_treat_unconfirmed_alternate_as_seated": "SG07",
    "sg07_drop_lapsed_reassessment_cap": "SG07",
    "sg07_keep_lapsed_viability_complement": "SG07",
    "sg07_auto_revive_struck_criterion": "SG07",
    "sg07_replay_sanction_financials_on_lapse": "SG07",
    "sg07_count_yes_votes_only_on_merits": "SG07",
    "sg07_skip_source_attestation_payload_check": "SG07",
    "sg07_allow_source_griefing_on_approval": "SG07",
    "sg07_reset_clock_on_delivery_or_skip_elapsed": "SG07",
    "sg07_skip_proposed_handoff_sweep": "SG07",
    "sg07_allow_unexplained_direct_persist": "SG07",
    "sg07_treat_legacy_unknown_as_clean": "SG07",
    "sg07_skip_audit_table_digest_check": "SG07",
    "sg07_clear_lapse_on_conflicted_replacement": "SG07",
    "sg07_single_authority_clears_all_authorities": "SG07",
    "sg07_skip_emergency_delivery_recheck": "SG07",
    "sg07_ignore_round_deadline": "SG07",
    "sg07_allow_invalid_emergency_interval": "SG07",
    "sg07_ignore_round_stop_during_grant_delivery": "SG07",
    "sg07_skip_clock_in_handoff_preview": "SG07",
    "sg07_gate_alt_round_deadline_on_open_only": "SG07",
    "sg07_skip_emergency_majority_delivery_recheck": "SG07",
    "sg07_size_emergency_from_first_record": "SG07",
    "sg07_ignore_emergency_beneficiary_binding": "SG07",
    "sg07_attribute_emergency_use_to_beneficiary_total": "SG07",
    "sg07_skip_emergency_scope_check_at_delivery": "SG07",
    "sg07_overwrite_original_ballot_on_revalidation": "SG07",
    "sg07_evaluate_superseded_ballot_at_delivery": "SG07",
    "sg08_nominal_step3": "SG08",
    "sg08_nominal_rule_a": "SG08",
    "sg08_skip_floor_threshold": "SG08",
    "sg08_global_floor_stop": "SG08",
    "sg08_swap_equal_commons": "SG08",
    "sg08_count_aid_as_growth": "SG08",
    "sg08_net_before_clipping": "SG08",
    "sg08_credit_receipt_twice": "SG08",
    "sg08_ignore_scope_change": "SG08",
    "sg08_unattested_relaxation": "SG08",
    "sg08_keep_conflicted_vote": "SG08",
    "sg08_skip_ecology_digest": "SG08",
    "sg08_skip_transactional_anchor_check": "SG08",
    "sg08_drop_failed_initial_ballot": "SG08",
    "sg08_reconstruct_missing_physical_ids": "SG08",
})

if set(SWITCH_TO_GATE) != set(StageGFaults.switch_names()):
    raise RuntimeError("SWITCH_TO_GATE must match StageGFaults fields 1-to-1")
