"""Stage G v0.3 planted-fault switches (SG01-SG06)."""
from __future__ import annotations

from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import Mapping, Tuple

__all__ = ["StageGFaults", "SWITCH_TO_GATE"]


@dataclass(frozen=True)
class StageGFaults:
    publish_child_before_root: bool = False
    skip_durable_sync: bool = False
    advance_checkpoint_before_commit: bool = False
    accept_mutated_retry: bool = False
    skip_boot_chain_verification: bool = False
    delay_exhaustion_referral_until_overdue: bool = False
    drop_overflow_referral: bool = False
    route_to_barred_recipient: bool = False
    skip_current_stake_check: bool = False
    treat_dispatch_as_acknowledged: bool = False
    accept_mismatched_ack_digest: bool = False
    reset_clock_on_referral_or_ack: bool = False
    allow_local_fallback_on_timeout: bool = False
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
})

if set(SWITCH_TO_GATE) != set(StageGFaults.switch_names()):
    raise RuntimeError("SWITCH_TO_GATE must match StageGFaults fields 1-to-1")
