"""Stage G v0.1 planted-fault switches (SG01-SG05).

Every switch is off in normal operation. Enabling a switch lets the Stage G
acceptance suite and switch audit verify that each constitutional and
operational host guard catches its intended defect rather than relying on an
unrelated failure.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import Mapping, Tuple

__all__ = ["StageGFaults", "SWITCH_TO_GATE"]


@dataclass(frozen=True)
class StageGFaults:
    # SG01: Durable atomic commit & external RootCheckpoint boundary
    publish_child_before_root: bool = False
    skip_durable_sync: bool = False
    advance_checkpoint_before_commit: bool = False

    # SG02: Cold-boot crash recovery, anchor verification & idempotent replay
    accept_mutated_retry: bool = False
    skip_boot_chain_verification: bool = False

    # SG03: Immediate exhaustion & computational-overflow referral dispatch
    delay_exhaustion_referral_until_overdue: bool = False
    drop_overflow_referral: bool = False

    # SG04: Recipient independence & digest-bound acknowledgment logging
    route_to_barred_recipient: bool = False
    skip_current_stake_check: bool = False
    treat_dispatch_as_acknowledged: bool = False
    accept_mismatched_ack_digest: bool = False

    # SG05: Immutable suspension clocks & non-bypass
    reset_clock_on_referral_or_ack: bool = False
    allow_local_fallback_on_timeout: bool = False

    def any(self) -> bool:
        """Return True if any planted fault switch is enabled."""
        return any(getattr(self, f.name) for f in fields(self))

    def active(self) -> Tuple[str, ...]:
        """Return sorted names of all currently enabled switches."""
        return tuple(sorted(f.name for f in fields(self) if getattr(self, f.name)))

    @classmethod
    def switch_names(cls) -> Tuple[str, ...]:
        """Return all declared switch names in declaration order."""
        return tuple(f.name for f in fields(cls))

    @classmethod
    def only(cls, switch_name: str) -> "StageGFaults":
        """Construct a StageGFaults instance with exactly one switch enabled."""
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
})

if set(SWITCH_TO_GATE) != set(StageGFaults.switch_names()):
    raise RuntimeError("SWITCH_TO_GATE must match StageGFaults fields 1-to-1")
