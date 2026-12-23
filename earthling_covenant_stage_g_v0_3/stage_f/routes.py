"""Equal shares per distinct pending request when one request can be served by more than one route.

Each request is a source, each filing of it a route to one entity, and each commons above that entity a
limit. Shares are settled first, with rerouting allowed, so a second filing can never take supply from
another request that has no other way to be served. Routes are chosen afterwards: split equally where
limits allow, moved only where they do not. Exact fractions.
"""
from __future__ import annotations

from collections import deque
from fractions import Fraction
from typing import Collection, Dict, Hashable, Mapping, Optional, Sequence, Tuple, TypeVar

ZERO = Fraction(0)
K = TypeVar("K", bound=Hashable)
Group = Tuple[Collection[K], Fraction]
SOURCE, SINK = ("source",), ("sink",)


class _Flow:
    def __init__(self) -> None:
        self.room: Dict[tuple, Dict[tuple, Fraction]] = {}

    def edge(self, a: tuple, b: tuple, capacity: Fraction) -> None:
        out = self.room.setdefault(a, {})
        out[b] = out.get(b, ZERO) + capacity
        self.room.setdefault(b, {}).setdefault(a, ZERO)

    def send(self, a: tuple, b: tuple, amount: Fraction) -> None:
        self.room[a][b] -= amount
        self.room[b][a] += amount

    def reach(self, start: tuple) -> Dict[tuple, Optional[tuple]]:
        """Every node supply can still reach from `start`, with the step that led there."""
        came: Dict[tuple, Optional[tuple]] = {start: None}
        queue = deque([start])
        while queue:
            a = queue.popleft()
            for b in sorted(self.room.get(a, ()), key=str):
                if b not in came and self.room[a][b] > 0:
                    came[b] = a
                    queue.append(b)
        return came

    def saturate(self) -> None:
        while True:
            came = self.reach(SOURCE)
            if SINK not in came:
                return
            path, at = [], SINK
            while came[at] is not None:
                path.append((came[at], at))
                at = came[at]                                  # type: ignore[assignment]
            amount = min(self.room[a][b] for a, b in path)
            for a, b in path:
                self.send(a, b, amount)


def _network(
    want: Mapping[str, Fraction],
    routes: Mapping[str, Mapping[K, Fraction]],
    entity_room: Mapping[K, Fraction],
    groups: Sequence[Group],
) -> _Flow:
    g = _Flow()
    for r, amount in want.items():
        g.edge(SOURCE, ("request", r), amount)
        for k, most in routes[r].items():
            g.edge(("request", r), ("entity", k), most)
    above: Dict[int, Optional[int]] = {}
    for k in {k for m in routes.values() for k in m}:
        # Commons are nested, so the ones holding an entity form a single chain from small to large.
        chain = sorted((i for i, (keys, _) in enumerate(groups) if k in keys), key=lambda i: (len(groups[i][0]), i))
        g.edge(("entity", k), ("commons", chain[0]) if chain else SINK, entity_room[k])
        for i, up in zip(chain, chain[1:] + [None]):           # type: ignore[list-item]
            above[i] = up
    for i, up in above.items():
        g.edge(("commons", i), SINK if up is None else ("commons", up), groups[i][1])
    return g


def equal_shares(
    size: Mapping[str, Fraction],
    routes: Mapping[str, Mapping[K, Fraction]],
    entity_room: Mapping[K, Fraction],
    groups: Sequence[Group],
) -> Dict[str, Fraction]:
    """Raise all requests together, rerouting freely. One stops only when no routing lets it rise."""
    total = {r: ZERO for r in size}
    active = {r for r in size if size[r] > 0 and routes[r]}
    while active:
        level = max(size[r] for r in active)
        while True:
            want = {r: min(size[r], level) if r in active else total[r] for r in size}
            g = _network(want, routes, entity_room, groups)
            fresh = {a: dict(out) for a, out in g.room.items()}
            g.saturate()
            near = g.reach(SOURCE)
            if not any(g.room[SOURCE][("request", r)] > 0 for r in size if want[r] > 0):
                break
            # The cut that binds lets the requests behind it share `carry`. Solve for their common level.
            carry = sum((c for a in near if a != SOURCE for b, c in fresh[a].items() if b not in near), ZERO)
            behind = [r for r in size if ("request", r) in near]
            carry -= sum((total[r] for r in behind if r not in active), ZERO)
            sizes = sorted(size[r] for r in behind if r in active)
            for i, s in enumerate(sizes):
                if carry <= s * (len(sizes) - i):
                    level = carry / (len(sizes) - i)
                    break
                carry -= s
        total.update({r: min(size[r], level) for r in active})
        active = {r for r in active if total[r] < size[r] and SINK in g.reach(("request", r))}
    return total


def _split_equally(
    size: Mapping[str, Fraction],
    routes: Mapping[str, Mapping[K, Fraction]],
    entity_room: Mapping[K, Fraction],
    groups: Sequence[Group],
) -> Dict[Tuple[str, K], Fraction]:
    """Starting point for routes: raise requests together, each split equally over its usable routes."""
    paid = {(r, k): ZERO for r, m in routes.items() for k in m}
    left = [room for _, room in groups]
    spare = dict(entity_room)
    while True:
        live = {}
        for r, m in routes.items():
            if sum((paid[(r, k)] for k in m), ZERO) < size[r]:
                usable = [k for k, most in m.items() if paid[(r, k)] < most and spare[k] > 0
                          and all(left[i] > 0 for i, (keys, _) in enumerate(groups) if k in keys)]
                if usable:
                    live[r] = usable
        if not live:
            return paid
        rate = {(r, k): Fraction(1, len(ks)) for r, ks in live.items() for k in ks}
        per: Dict[K, Fraction] = {}
        for (_, k), v in rate.items():
            per[k] = per.get(k, ZERO) + v
        drain = [sum((v for k, v in per.items() if k in keys), ZERO) for keys, _ in groups]
        rise = min([size[r] - sum((paid[(r, k)] for k in routes[r]), ZERO) for r in live]
                   + [(routes[r][k] - paid[(r, k)]) / v for (r, k), v in rate.items()]
                   + [spare[k] / v for k, v in per.items()]
                   + [room / d for room, d in zip(left, drain) if d > 0])
        for pair, v in rate.items():
            paid[pair] += rise * v
        for k, v in per.items():
            spare[k] -= rise * v
        left = [room - rise * d for room, d in zip(left, drain)]


def equal_obligation_fill(
    routes: Mapping[str, Mapping[K, Fraction]],
    entity_room: Mapping[K, Fraction],
    groups: Sequence[Group],
) -> Dict[K, Fraction]:
    """Share what is left equally per distinct request. Returns what each entity receives in all."""
    size = {r: max(m.values(), default=ZERO) for r, m in routes.items()}
    total = equal_shares(size, routes, entity_room, groups)
    g = _network(total, routes, entity_room, groups)
    start = _split_equally(size, routes, entity_room, groups)
    for r, m in routes.items():
        first = sum((start[(r, k)] for k in m), ZERO)
        keep = min(Fraction(1), total[r] / first) if first > 0 else ZERO
        for k in m:
            amount = start[(r, k)] * keep
            chain = sorted((i for i, (keys, _) in enumerate(groups) if k in keys),
                           key=lambda i: (len(groups[i][0]), i))
            hops = [SOURCE, ("request", r), ("entity", k), *(("commons", i) for i in chain), SINK]
            for a, b in zip(hops, hops[1:]):
                g.send(a, b, amount)
    g.saturate()
    out: Dict[K, Fraction] = {}
    for r, m in routes.items():
        for k in m:
            out[k] = out.get(k, ZERO) + g.room[("entity", k)][("request", r)]
    return out
