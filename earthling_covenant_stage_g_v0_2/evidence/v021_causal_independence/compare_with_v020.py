"""Show that v0.21 pays, moves, withholds and debits exactly what v0.20 does on the standard random trees.

Run the first command from the root of each release, then compare the two files.

    PYTHONPATH=. python3 -B <this file> dump out.json [trees]
    python3 -I <this file> compare v020.json v021.json

For every round of tests/random_orders.play and compete, one line per holon records the order applied, the
total delivered, supply kept back, exception cost, each award, the transfer journal and every loss balance.
Each tree's rounds are hashed together. Reasons given for setting an order aside are left out, because
section 5 can change which reason is stated first without changing what anyone receives.
"""
import hashlib
import json
import sys


def dump(path, count):
    from stage_f.coupling import HolonTree
    from tests import random_orders
    real, log, out = HolonTree.run_round, [], {}

    def traced(self, rnd, inputs, *args, **kwargs):
        rep = real(self, rnd, inputs, *args, **kwargs)
        log.append((rnd, tuple(sorted(
            (n, r.panel_order_applied, str(r.delivered_total), str(r.kept_back), str(r.exception_cost),
             tuple((e, str(v.preservation)) for e, v in sorted(r.awards.items())),
             str(r.record.payload.get("preservation_transfers")),
             tuple(sorted((loss, str(self.loss_usage(loss))) for loss in self.losses)))
            for n, r in rep.nodes.items()))))
        return rep

    HolonTree.run_round = traced
    for seed in range(count):
        log.clear()
        broken = random_orders.play(seed)[0] + random_orders.compete(seed)[0]
        out[seed] = [len(broken), len(log), hashlib.sha256(repr(log).encode()).hexdigest()]
    with open(path, "w") as fh:
        json.dump(out, fh)
    print(len(out), "trees,", sum(v[1] for v in out.values()), "rounds recorded")


def compare(a, b):
    a, b = (json.load(open(p)) for p in (a, b))
    differing = sorted(int(s) for s in set(a) | set(b) if a.get(s) != b.get(s))
    print(f"{len(a)} and {len(b)} trees, {sum(v[1] for v in b.values())} rounds, "
          f"{sum(v[0] for v in b.values())} broken rules, {len(differing)} trees differ {differing[:20]}")
    return bool(differing) or len(a) != len(b)


if __name__ == "__main__":
    if sys.argv[1] == "dump":
        dump(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3000)
    else:
        sys.exit(compare(sys.argv[2], sys.argv[3]))
