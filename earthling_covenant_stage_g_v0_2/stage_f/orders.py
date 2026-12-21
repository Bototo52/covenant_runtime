"""How panel orders, and the exceptions some of them carry, combine across the tree.

The automatic division is the measure. No order, alone or with others, may deliver less inside its holon
than that, or less of what is verified, unless an approved exception covers the difference. Nothing here
changes what anyone outside the orders' holons gets.

An exception answers only for what its own order costs inside its own holon. It never covers what another
order does there, or what any order does elsewhere. What it costs is viable preservation missed: supply
kept back, or verified need passed over for an unconfirmed one. Each missed unit is counted once against
the registered loss the exception prevents, however many holons it was missed in.

An exception lacking valid, current and independently established authority leaves ordinary preservation
intact pending review (Gate v1.3, Amendment 1). Its whole order is set aside, not just the exception, when:
- it cites no registered loss, or the loss is not in force this round (checked before settlement),
- a holon other than the order's own would lose more than it has separately approved, or
- the count would reach the loss's ceiling. Debits are added up against the balance before the round, and
  every order that competes for too little room is set aside, so no order wins by its place in the tree.

Gate v1.3 Amendment 4 (v0.18):
- Every branch is settled against the same automatic division. Where branches together want more of a shared
  commons than the automatic division leaves free there, the orders competing for that extra supply are
  referred together and the rest are settled again. Supply an exception keeps back is never free.
- Separate branches that rely on different effective ceilings for one loss are referred together. Nested
  orders covering the same withholding count it once, and their cumulative use must stay strictly below every
  effective ceiling that governs it, so a higher tier cannot reimpose a cut once a lower limit binds.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Callable, Collection, Dict, List, Mapping, Sequence, Tuple

from stage_f.attribution import Transfer, match, verify
from stage_f.faults import StageFFaults
from stage_f.recognition import EntityKey

ZERO = Fraction(0)
Table = Mapping[EntityKey, Fraction]
Lost = Tuple[Fraction, Fraction]                 # (of all preservation, of what is verified)


@dataclass(frozen=True)
class Standing:
    """One order, and what it would deliver with no other order in the tree and nothing handed on."""
    order: Any                                   # PanelOrder
    asks: Table
    result: Table


@dataclass(frozen=True)
class Use:
    """An exception in use for one round, as the holon that granted it records it."""
    order_id: str
    loss: str
    kept_back: Fraction                          # supply left in this holon's commons
    cost: Fraction                               # viable preservation its order cost this holon
    counted: Fraction                            # added to the loss here, beyond what holons inside have added
    affected: Tuple[Tuple[EntityKey, Fraction], ...]   # physical withholding only
    displaced: Tuple[Tuple[EntityKey, Fraction], ...] = ()

    @property
    def reviewed(self):
        return self.affected + self.displaced


@dataclass(frozen=True)
class Division:
    paid: Dict[EntityKey, Fraction]
    applied: Dict[str, str]                      # holon -> order
    aside: Dict[str, str]                        # holon -> order and reason
    uses: Dict[str, Use]
    reallocation_cuts: Mapping[str, Tuple[Tuple[str, Fraction, Tuple[str, ...]], ...]] = MappingProxyType({})
    auto: Table = MappingProxyType({})
    transfers: Tuple[Transfer, ...] = ()
    additional: Table = MappingProxyType({})
    inquiry: Any = None                          # Amendment 5 section 5: the round settled again with fewer orders


def total(table: Table, keys: Collection[EntityKey]) -> Fraction:
    return sum((table[k] for k in keys), ZERO)


class Orders:
    def __init__(
        self,
        ancestors: Mapping[str, Tuple[str, ...]],              # self first, root last
        inside: Mapping[str, Sequence[EntityKey]],             # every commons -> the claimants drawing on it
        need: Table,
        unconfirmed: Collection[EntityKey],
        auto: Table,
        divide: Callable[[Table, Table, Mapping[str, Fraction]], Dict[EntityKey, Fraction]],
        loss_so_far: Mapping[str, Fraction],
        ceilings: Mapping[str, Fraction],
        may_lose: Callable[[Any, EntityKey], Fraction],
        faults: StageFFaults = StageFFaults(),
        overdue_cuts: Callable[[Mapping[str, Any], Table], Dict[str, str]] = lambda _orders, _paid: {},
        shared: Sequence[Tuple[str, Collection[EntityKey], Fraction]] = (),
    ) -> None:
        """`divide(asks, spent, kept)` shares out what `spent` and the supply kept in each holon leave.

        `ceilings` gives, for each order, the ceiling it may rely on this round. `may_lose(order, claimant)` is
        what the claimant's own holon has approved for the order's exception. `overdue_cuts(orders, paid)` checks
        proposed awards against inherited overdue review deadlines. `shared` lists each commons as (name, the
        claimants drawing on it, the preservation it may supply this round).
        """
        self.ancestors, self.inside, self.need, self.auto = ancestors, inside, need, auto
        self.verified = {n: [k for k in keys if k not in unconfirmed] for n, keys in inside.items()}
        self.divide, self.loss_so_far, self.faults = divide, loss_so_far, faults
        self.ceilings, self.may_lose, self.overdue_cuts = ceilings, may_lose, overdue_cuts
        self.shared = tuple((name, frozenset(keys), room) for name, keys, room in shared)
        self._standing: Mapping[str, Standing] = {}
        self.admissible: Dict[str, Standing] = {}
        self._solo_debit: Dict[Tuple[str, str], Fraction] = {}
        self.protections: Dict[Tuple[str, EntityKey], Fraction] = {}
        self._solo = False

    def _related(self, a: str, b: str) -> bool:
        """One holon is the other or lies inside it."""
        return a in self.ancestors[b] or b in self.ancestors[a]

    def _limit(self, n: str, use: Use) -> Fraction:
        """The lowest effective ceiling governing what n's order withholds (Amendment 4 section 3).

        Besides its own, that is the ceiling of every order carried out as written this round that cites the same
        loss from a holon inside n where n's order takes someone below the automatic division.
        """
        within = {m for k, _ in use.reviewed for m in self.ancestors[k[0]] if m != n and n in self.ancestors[m]}
        # A spent ceiling still protects the same claimant under Amendment 4.
        # A refused order itself is never in the comparison set.
        retained = [self.protections[use.loss, k] for k, _ in use.reviewed
                    if (use.loss, k) in self.protections]
        return min([self.ceilings[use.order_id]] + retained + [
            self.ceilings[s.order.order_id] for m, s in self._standing.items()
            if m in within and s.order.exception is not None and s.order.loss_id == use.loss])

    def _over_budget(self, uses: Mapping[str, Use], used: Mapping[str, Fraction]) -> Dict[str, str]:
        """Group active exception uses by loss.

        Separate branches that rely on different effective ceilings are referred together. The rest are referred
        together if their joint debit, counted once, would reach the lowest ceiling governing any of them.
        """
        by_loss: Dict[str, List[Tuple[str, Use]]] = {}
        for n, use in uses.items():
            by_loss.setdefault(use.loss, []).append((n, use))
        out: Dict[str, str] = {}
        for loss, group in by_loss.items():
            # Keep a nonempty referral set even if every solo debit is zero.
            # Solo debit determines referral eligibility only. Every live use
            # still contributes its counted share and its governing limit.
            active = [(n, use) for n, use in group if self._solo_debit.get((n, loss), ZERO) > ZERO] or group
            split = {n for n, use in active for m, other in active
                     if self.ceilings[use.order_id] != self.ceilings[other.order_id] and not self._related(n, m)}
            for n in split:
                out[n] = f"competing orders for loss {loss!r} disagree on its effective ceiling; referred for review"
            rest = [(n, use) for n, use in group if n not in split]
            active_rest = [] if split else [(n, use) for n, use in active if n not in split]
            together = sum((use.counted for _, use in rest), ZERO)
            if rest and not used.get(loss, ZERO) + together < min(self._limit(n, use) for n, use in rest):
                for n, _ in active_rest:
                    out[n] = f"combined debits for loss {loss!r} reach or exceed its ceiling; referred for review"
        return out

    def _competing(self, left: Mapping[str, Standing], tops: Sequence[str], paid: Table) -> Dict[str, str]:
        """Orders whose branches want more of a shared commons than is free there (Amendment 4 section 1).

        Free supply is what the commons may supply less what the automatic division already gives. Supply an
        exception keeps back stays part of that division, so it is never free. Within a competing branch, the
        orders that would draw more than the automatic division by themselves are referred; if none would, all are.
        """
        out: Dict[str, str] = {}
        for name, keys, room in self.shared:
            more = {}
            for top in tops:
                mine = [k for k in self.inside[top] if k in keys]
                extra = total(paid, mine) - total(self.auto, mine)
                if extra > 0:
                    more[top] = extra
            free = room - total(self.auto, keys)
            if sum(more.values(), ZERO) > free:
                wanted = sum(more.values(), ZERO)
                for top in more:
                    members = [n for n in left if top in self.ancestors[n]]
                    grows = [n for n in members
                             if total(left[n].result, self.inside[n]) > total(self.auto, self.inside[n])]
                    for n in grows or members:
                        out[n] = (f"competing orders together want {wanted} more of {name}'s supply, and only {free} "
                                  "is free; referred for review")
        return out

    def settle(self, standing: Mapping[str, Standing], aside: Mapping[str, str]) -> Division:
        """Settle each candidate alone to completion before any joint referral.

        Lower tiers run first. An exhausted limit can protect against the same
        deprivation at a higher tier without conferring a vote in the inquiry.
        """
        self.admissible = {}
        self.protections = {}
        reasons = dict(aside)
        self._solo_debit = {}
        self._solo = True
        for n in sorted(standing, key=lambda h: (-len(self.ancestors[h]), h)):
            candidate = standing[n]
            single = self._resolve({n: candidate}, {})
            if n in single.applied:
                self.admissible[n] = candidate
                use = single.uses.get(n)
                if use is not None:
                    self._solo_debit[n, use.loss] = use.counted
            else:
                reasons.update(single.aside)
        self._solo = False
        if len(standing) == 1:
            return replace(single, aside=reasons)
        return self._resolve(self.admissible, reasons)

    def replay(self, holons: Collection[str]) -> Division:
        """Reuse opening protections and admission, varying only the live orders."""
        return self._resolve({n: s for n, s in self.admissible.items() if n in holons}, {})

    def _resolve(self, standing: Mapping[str, Standing], aside: Mapping[str, str]) -> Division:
        left, aside = dict(standing), dict(aside)

        def drop(why: Mapping[str, str]) -> None:
            for n, reason in why.items():
                if n in left:
                    aside[n] = f"{left.pop(n).order.order_id}: {reason}"

        # An exception that would cost another holon anything needs that holon's own approval first.
        for n, s in standing.items():
            if s.order.exception is not None and any(self._lost(n, s.result)):
                unasked = {k[0] for k, cut in self._cuts(n, s) if k[0] != n and cut > self.may_lose(s.order, k)}
                if unasked:
                    drop({n: f"no approval in force covers what {' and '.join(sorted(unasked))} would lose; "
                             "referred for review"})

        while True:
            self._standing = dict(left)
            paid = dict(self.auto)
            dropped: Dict[str, str] = {}
            # Solve each independent top subtree against the immutable pre-order baseline self.auto so no sibling
            # can consume supply withheld by another sibling's exception, regardless of holon name or traversal order.
            subtree_results: List[Dict[EntityKey, Fraction]] = []
            tops = [n for n in left if not any(a in left for a in self.ancestors[n][1:])]
            for top in tops:
                members = [n for n in left if top in self.ancestors[n]]
                problems, result = self._together(members, left, self.auto)
                dropped.update(problems)
                if not problems:
                    subtree_results.append(result)
            for result in subtree_results:
                paid.update(result)
            if dropped:
                drop(dropped)                                  # and settle the others again without them
                continue
            competing = self._competing(left, tops, paid)      # branches wanting the same free supply
            if competing:
                drop(competing)
                continue
            # Verify the final combined awards before committing: paired orders cannot repeat an overdue cut.
            joint_overdue = self.overdue_cuts({n: s.order for n, s in left.items()}, paid)
            if joint_overdue:
                drop(joint_overdue)
                continue
            applied_map = {n: s.order.order_id for n, s in left.items()}
            # No attribution can make a refused order admissible. Recheck the final
            # debits across the whole tree, including any newly binding exception.
            if not left or self.faults.orders_can_cancel:
                return Division(paid, applied_map, aside, {}, auto=self.auto)
            refused, physical, cuts, moves, additional = self._account(left, paid, applied_map)
            if refused:
                drop(refused)
                continue
            # An order answers for its full physical cost. Only the group
            # check below uses the debit net of overlapping loss charges.
            single_over = {
                n: (f"its exception does not cover what it would cost: the ceiling for loss "
                    f"{use.loss!r} would be reached; referred for review")
                for n, use in physical.items()
                if not self.loss_so_far.get(use.loss, ZERO) + use.cost < self._limit(n, use)
            }
            if single_over:
                if self._solo:
                    for n in single_over:
                        use = physical[n]
                        # An inherited limit can block the entire order without
                        # becoming a new limit on its other claimants.
                        bound = self.ceilings[use.order_id]
                        if self.loss_so_far.get(use.loss, ZERO) + use.counted < bound:
                            continue
                        for k, _ in use.reviewed:
                            self.protections[use.loss, k] = min(
                                bound, self.protections.get((use.loss, k), bound))
                drop(single_over)
                continue
            final_over = self._over_budget(physical, self.loss_so_far)
            if final_over:
                drop(final_over)
                continue
            return Division(paid, applied_map, aside, physical, cuts, self.auto, moves,
                            MappingProxyType(additional))

    def _together(
        self, members: Sequence[str], left: Mapping[str, Standing], paid: Table,
    ) -> Tuple[Dict[str, str], Dict[EntityKey, Fraction]]:
        """Settle one order and all those below it. Return refusal reasons and proposed awards."""
        f, top = self.faults, members[-1]
        beyond = {k: v for k, v in paid.items() if k not in set(self.inside[top])}
        asks = dict(left[top].asks)
        for n in members:
            for k, v in left[n].asks.items():
                asks[k] = min(asks[k], v)
        assigned = self.divide(asks, beyond, {})
        if f.orders_can_cancel:
            return {}, assigned
        names = " and ".join(sorted(left[n].order.order_id for n in members))
        least = min(total(left[n].result, self.inside[n])
                    + total(self.auto, [k for k in self.inside[top] if k not in set(self.inside[n])]) for n in members)
        if total(assigned, self.inside[top]) < least:
            return {n: f"{names} together deliver less than either would alone" for n in members}, assigned

        own = {n: self._lost(n, left[n].result) for n in members}
        live = [n for n in members if left[n].order.exception is not None and any(own[n])]
        result = self._hand_on(live, left, assigned, beyond, own)
        if f.withhold_without_exception:
            return {}, result
        lost = self._lost(top, result)
        if lost[0] > self._covered(top, live, own, result, 0):
            return {n: f"{names} would deliver less than the automatic division" for n in members}, result
        if lost[1] > self._covered(top, live, own, result, 1):
            return {n: f"{names} would displace demonstrated continuity without an approved exception"
                    for n in members}, result
        return {}, result

    def _hand_on(self, live: Sequence[str], left: Mapping[str, Standing], assigned: Table, beyond: Table,
                 own: Mapping[str, Lost]) -> Dict[EntityKey, Fraction]:
        """Pass on what the orders leave, except what the exceptions in use keep back.

        Where an exception is in use, nobody in its holon gets more than its order gives, and the supply it
        keeps back is not on offer to anyone else.
        """
        if self.faults.withhold_without_exception:
            return dict(assigned)
        most = {k: min([self.need[k]] + [left[n].asks[k] for n in live if k in left[n].asks]) for k in assigned}
        unmet = {k: most[k] - v for k, v in assigned.items() if most[k] > v}
        kept = {n: self._covered(n, live, own, assigned, 0) for n in self._nearest(None, live)}
        extra = self.divide(unmet, {**beyond, **assigned}, kept)
        return {k: v + extra.get(k, ZERO) for k, v in assigned.items()}

    # -- what is missed, and who answers for it -----------------------------------------------------------

    def _cuts(self, n: str, s: Standing) -> Tuple[Tuple[EntityKey, Fraction], ...]:
        """Everyone in n whom this order takes below the automatic division, and by how much."""
        return tuple((k, self.auto[k] - s.result[k]) for k in self.inside[n] if self.auto[k] > s.result[k])

    def _reallocation_cuts(self, moves, uses):
        """Review records for the actual donor amounts, grouped by governing order."""
        by_node = {}
        amounts = {}
        # A single exception cutting one claimant has a single WITHHELD review.
        # Its internal transfer is still journaled in full. A separate governing
        # order triggers its own expedited case, even if an exception overlaps.
        under_review = {(u.order_id,k) for u in uses.values() for k,_ in u.reviewed}
        for move in moves:
            if (move.order_id, move.donor) in under_review:
                continue
            key = (move.donor, move.order_id)
            amounts[key] = amounts.get(key, ZERO) + move.amount
        for ((node_id, entity_id), oid), uncovered in sorted(amounts.items()):
            anc_orders = (oid,)
            if uncovered > ZERO:
                by_node.setdefault(node_id, []).append((entity_id, uncovered, anc_orders))
        return MappingProxyType({n: tuple(items) for n, items in by_node.items()})

    def _lost(self, n: str, table: Table) -> Lost:
        """How far `table` falls short of the automatic division inside n."""
        return (max(ZERO, total(self.auto, self.inside[n]) - total(table, self.inside[n])),
                max(ZERO, total(self.auto, self.verified[n]) - total(table, self.verified[n])))

    def _nearest(self, n: Any, live: Collection[str]) -> List[str]:
        """The outermost holons in `live` strictly inside n, or in the whole tree if n is None."""
        below = [m for m in live if n is None or (m != n and n in self.ancestors[m])]
        return [m for m in below if not any(a in below for a in self.ancestors[m][1:])]

    def _covered(self, n: str, live: Collection[str], own: Mapping[str, Lost], table: Table, kind: int) -> Fraction:
        """How much of what n loses under `table` the exceptions in use inside it, and its own, answer for."""
        below = sum((self._covered(m, live, own, table, kind) for m in self._nearest(n, live)), ZERO)
        return max(below, min(self._lost(n, table)[kind], own[n][kind] + below)) if n in live else below

    def _account(self, left, paid, applied):
        """Compute the matched journal after admissibility, independently of solo awards."""
        # A claim is eligible only on its own supply path, under an active exception
        # that directs its reduction, within the currently independent approval.
        limits, cover = {}, {}
        for n, s in left.items():
            if s.order.exception is None:
                continue
            limits[n] = {}
            for k, cap in self._cuts(n, s):
                if paid[k] >= self.auto[k]:
                    continue
                bound = cap if k[0] == n else min(cap, self.may_lose(s.order, k))
                if bound > ZERO:
                    limits[n][k] = bound
                    cover[k] = max(cover.get(k, ZERO), bound)
        moves, held, additional = match(self.ancestors, self.auto, paid, applied, cover)
        verify(self.ancestors, self.auto, paid, applied, moves, held, additional)

        # A lawful combination may have no lawful assignment of its physical
        # residuals. Refer that group and solve again from the opening state.
        def refer(keys):
            tops = {next(a for a in reversed(self.ancestors[k[0]]) if a in left) for k in keys}
            return ({n: "no approval in force covers the residual preservation cut; referred for review"
                     for n in left if tops.intersection(self.ancestors[n])}, {}, {}, (), {})

        missing = [k for k, v in held.items() if v > cover.get(k, ZERO)]
        if missing and not self.faults.withhold_without_exception:
            return refer(missing)
        physical = self._uses(left, limits, held, moves, paid)
        for top in self._nearest(None, left):
            under = [n for n in physical if top in self.ancestors[n]]
            required = max(self._lost(top, paid))
            if required > sum((physical[n].cost for n in under), ZERO) and not self.faults.withhold_without_exception:
                return refer(self.inside[top])
        return {}, physical, self._reallocation_cuts(moves, physical), moves, additional

    def _uses(self, left, limits, held, moves, paid):
        """Report each order's own impact. Shared loss usage counts overlapping units once."""
        out, charged, subtree = {}, {}, {}
        for n in sorted(limits, key=lambda node: (-len(self.ancestors[node]), node)):
            order = left[n].order
            loss = order.loss_id
            affected = {k:min(held[k], cap) for k,cap in limits[n].items() if k in held}
            kept = sum(affected.values(), ZERO)
            # Displacement is a service cost, never a second physical withholding.
            # It requires a verified donor and a gain by an unconfirmed recipient.
            verified = self.verified[n]
            displaced = {}
            for m in moves:
                if (m.donor in limits[n] and m.donor in verified and m.recipient in self.inside[n]
                        and m.recipient not in verified):
                    displaced[m.donor] = displaced.get(m.donor, ZERO) + m.amount
            for k in displaced:
                displaced[k] = min(displaced[k], limits[n][k]-affected.get(k, ZERO))
            displaced = {k:v for k,v in displaced.items() if v>ZERO}
            verified_cut = sum((v for k,v in affected.items() if k in verified), ZERO)
            verified_cost = min(self._lost(n, paid)[1], verified_cut + sum(displaced.values(), ZERO))
            cost = max(kept, verified_cost)
            if cost == ZERO:
                continue
            # Per-claimant overlap prevents different siblings' losses from cancelling.
            shares = dict(affected)
            if cost > kept:
                weight = sum(displaced.values(), ZERO)
                for k,v in displaced.items():
                    shares[k] = shares.get(k, ZERO) + v * (cost-kept) / weight
            debit = ZERO
            for k, amount in shares.items():
                old = charged.get((loss,k), ZERO)
                debit += max(ZERO, amount-old)
                charged[loss,k] = max(old, amount)
            # The physical total at this tier includes lower tiers. Overlap on
            # one claimant counts once. Cost, debit and affected remain local.
            subtree[n] = dict(affected)
            for child in self._nearest(n, out):
                for k, amount in subtree[child].items():
                    subtree[n][k] = max(subtree[n].get(k, ZERO), amount)
            idle = sum(subtree[n].values(), ZERO)
            out[n] = Use(order.order_id, loss, idle, cost, debit,
                         tuple(sorted(affected.items())), tuple(sorted(displaced.items())))
        return out
