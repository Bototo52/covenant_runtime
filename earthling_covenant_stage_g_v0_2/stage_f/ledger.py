"""SF09: one hash chain per holon, with every parent record binding its children's records."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import hmac
import json
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from stage_e.stage_bcde_bridge import _encode_value, canonical_digest
from stage_f.faults import StageFFaults

MODEL_VERSION = "stage_f_v0.25"
GENESIS = "0" * 64

__all__ = ["MODEL_VERSION", "GENESIS", "LedgerRecord", "RootCheckpoint", "canonical_digest",
           "make_record", "verify_records"]


@dataclass(frozen=True)
class LedgerRecord:
    seq: int
    prev_hash: str
    round_num: int
    node_id: str
    payload: Mapping[str, Any]
    entry_hash: str


@dataclass(frozen=True)
class RootCheckpoint:
    """Held outside the tree. Without it, a fully rewritten history looks consistent."""
    seq: int
    head_hash: str


def _hash(seq: int, prev: str, round_num: int, node_id: str, payload: Mapping[str, Any]) -> str:
    body = json.dumps([MODEL_VERSION, seq, prev, round_num, node_id, _encode_value(payload)],
                      separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def make_record(prev: Optional[LedgerRecord], round_num: int, node_id: str,
                payload: Mapping[str, Any]) -> LedgerRecord:
    seq = prev.seq + 1 if prev else 1
    prev_hash = prev.entry_hash if prev else GENESIS
    frozen = MappingProxyType(dict(payload))
    return LedgerRecord(seq, prev_hash, round_num, node_id, frozen,
                        _hash(seq, prev_hash, round_num, node_id, frozen))


def _physical_identities_hold(p: Mapping[str, Any]) -> bool:
    if p["commons"] is None:
        return True
    c = p["commons"]
    used = p["delivered_total"]
    return (
        c["extraction"] == used - c["reserve_draw"] + c["reserve_deposit"]
        and c["post_harvest_stock"] == c["opening_stock"] - c["extraction"]
        and c["closing_stock"] == c["post_harvest_stock"] + c["growth"] + c["realized_shock"]
        and c["closing_reserve"] == c["opening_reserve"] + c["reserve_deposit"] - c["reserve_draw"]
        and c["closing_stock"] + c["closing_reserve"]
        == c["opening_stock"] + c["opening_reserve"] - used + c["growth"] + c["realized_shock"]
    )


def verify_records(
    records: Mapping[str, Sequence[LedgerRecord]],
    children: Mapping[str, Tuple[str, ...]],
    paths: Mapping[str, str],
    root_id: str,
    topology_version: str,
    anchor: RootCheckpoint,
    faults: StageFFaults = StageFFaults(),
) -> List[str]:
    """Recompute everything from the leaves. Returns the problems found; an empty list means it verifies."""
    root_chain = records.get(root_id, ())
    if faults.trust_stored_parent_digest:
        ok = anchor.seq == 0 or (len(root_chain) >= anchor.seq
                                 and root_chain[anchor.seq - 1].entry_hash == anchor.head_hash)
        return [] if ok else ["root digest differs from checkpoint"]

    problems: List[str] = []
    if set(records) != set(paths):
        problems.append("holons missing or added")
        return problems
    recomputed: Dict[str, List[str]] = {}
    for node_id, chain in records.items():
        prev_hash, prev = GENESIS, None
        hashes: List[str] = []
        for i, rec in enumerate(chain, start=1):
            p = rec.payload
            here = f"{node_id} record {i}"
            digest = _hash(rec.seq, rec.prev_hash, rec.round_num, rec.node_id, p)
            hashes.append(digest)
            if rec.seq != i or rec.prev_hash != prev_hash or rec.node_id != node_id:
                problems.append(f"{here}: broken chain position")
            if not hmac.compare_digest(digest, rec.entry_hash):
                problems.append(f"{here}: contents do not match digest")
            if (p.get("path"), p.get("topology_version"), p.get("round_num")) != (
                    paths[node_id], topology_version, rec.round_num):
                problems.append(f"{here}: wrong path, topology or round")
            try:
                if not _physical_identities_hold(p):
                    problems.append(f"{here}: physical identity fails")
                direct = sum((sum(row[1:], Fraction(0)) for row in p["awards"]), Fraction(0))
                transfers = sum((t for _, t in p["transfers"]), Fraction(0))
                if p["delivered_total"] != direct + transfers:
                    problems.append(f"{here}: delivered total is not direct use plus transfers")
                if prev is not None:
                    if rec.round_num != prev.round_num + 1:
                        problems.append(f"{here}: round gap")
                    if p["commons"] is not None and (
                        p["commons"]["opening_stock"] != prev.payload["commons"]["closing_stock"]
                        or p["commons"]["opening_reserve"] != prev.payload["commons"]["closing_reserve"]
                    ):
                        problems.append(f"{here}: opening state is not the previous closing state")
            except (KeyError, TypeError, ValueError, AttributeError, IndexError):
                problems.append(f"{here}: malformed payload")
            prev_hash, prev = digest, rec
        recomputed[node_id] = hashes

    lengths = {len(chain) for chain in records.values()}
    if len(lengths) > 1:
        problems.append("chains have different lengths")
    else:
        for node_id, kids in children.items():
            for i, rec in enumerate(records[node_id]):
                digests = tuple((k, recomputed[k][i]) for k in sorted(kids))
                receipts = tuple((k, records[k][i].payload.get("delivered_total")) for k in sorted(kids))
                if rec.payload.get("child_digests") != digests:
                    problems.append(f"{node_id} record {i + 1}: child digests do not match")
                if rec.payload.get("transfers") != receipts:
                    problems.append(f"{node_id} record {i + 1}: transfers differ from what the children received")
    if anchor.seq and (len(root_chain) < anchor.seq
                       or not hmac.compare_digest(recomputed[root_id][anchor.seq - 1], anchor.head_hash)):
        problems.append("root history differs from the external checkpoint")
    return problems
