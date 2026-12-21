"""Independent variable-ceiling sweep. Run with Python 3.12+, cases and seed."""
from collections import Counter
from fractions import Fraction as F
import random
import sys
from types import SimpleNamespace

from solver_properties import build, relabel
from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing


def solve(c, limits, reverse=False):
    def ordered(d):
        return dict(reversed(list(d.items()))) if reverse else dict(d)
    def divide(asks, spent, kept):
        room = sum(c.auto.values()) - sum(spent.values()) - sum(kept.values())
        return preservation_fill(asks, (), [(list(asks), room)], {})
    inside = {h: list(reversed(keys)) if reverse else keys for h,keys in c.inside.items() if keys}
    solver = Orders(ordered(c.anc), ordered(inside), dict.fromkeys(c.auto,F(2)),
                    c.unconfirmed, ordered(c.auto), divide, dict(c.used), ordered(limits), lambda *_: F(2))
    orders = {n:Standing(SimpleNamespace(order_id=n,exception=True,loss_id=L),ordered(a),ordered(a))
              for n,(a,L) in c.proposals.items()}
    return solver, solver.settle(ordered(orders),{})


def check(c, caps, rng):
    s,r = solve(c,caps)
    counts = Counter(trees=1,uses=len(r.uses),protections=len(s.protections),moves=len(r.transfers))
    replay = s.replay(set(s.admissible))
    assert (r.paid,r.applied,r.uses)==(replay.paid,replay.applied,replay.uses), 'replay'
    out, incoming = Counter(), Counter()
    for t in r.transfers:
        assert t.amount > 0 and all(t.jurisdiction in c.anc[k[0]] for k in (t.donor,t.recipient))
        out[t.donor] += t.amount
        incoming[t.recipient] += t.amount
    assert all(v <= c.auto[k]-r.paid[k] for k,v in out.items()), 'donor'
    assert all(v <= r.paid[k]-c.auto[k] for k,v in incoming.items()), 'recipient'
    for loss in c.losses:
        uses = {n:u for n,u in r.uses.items() if u.loss==loss}
        if not uses:
            continue
        # Reconstruct the per-claimant union independently of the solver's counted field.
        shares, bounds = {}, []
        for n,u in uses.items():
            governed = [caps[n]]
            for k,_ in u.reviewed:
                if (loss,k) in s.protections:
                    governed.append(s.protections[loss,k])
                for m in r.applied:
                    if n != m and n in c.anc[m] and m in c.anc[k[0]] and c.proposals[m][1]==loss:
                        governed.append(caps[m])
            bounds.extend(governed)
            assert c.used[loss]+u.cost < min(governed), ('individual',n)
            local = Counter(dict(u.affected))
            extra = u.cost-sum(local.values())
            if extra:
                displaced = dict(u.displaced)
                for k,v in displaced.items():
                    local[k] += extra*v/sum(displaced.values())
            for k,v in local.items():
                shares[k] = max(shares.get(k,F(0)),v)
        total = sum(shares.values())
        assert total==sum(u.counted for u in uses.values()), 'overlap'
        assert c.used[loss]+total < min(bounds), ('group',loss,total,min(bounds))
        counts['groups'] += 1
        counts['mixed_limits'] += len(set(bounds))>1
    for rename in (False, True):
        if rename:
            other, names, key = relabel(c,rng)
        else:
            other, names, key = c, {n:n for n in c.anc}, lambda k:k
        _, result = solve(other,{names[n]:v for n,v in caps.items()},reverse=not rename)
        assert {key(k):v for k,v in r.paid.items()}==result.paid, ('awards',rename)
        assert {names[n] for n in r.applied}==set(result.applied), ('applied',rename)
        assert {names[n]:(u.cost,u.counted) for n,u in r.uses.items()}=={
            n:(u.cost,u.counted) for n,u in result.uses.items()}, ('debit',rename)
    return counts


def main(cases, seed):
    if not __debug__ or cases < 1:
        raise SystemExit('Run without -O and give a positive case count')
    rng = random.Random(seed)
    totals = Counter()
    for i in range(cases):
        c = build(rng)
        caps = {n:F(rng.randint(1,8),4) for n in c.proposals}
        try:
            totals.update(check(c,caps,rng))
        except Exception:
            print('seed',seed,'index',i,'limits',caps,'case',c)
            raise
    print('PASS',seed,dict(totals))


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv)>1 else 12000,
         int(sys.argv[2]) if len(sys.argv)>2 else 242)
