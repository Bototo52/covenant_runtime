"""Run the original order and causal checks together. Record matching fields on each call."""
import hashlib
import sys
import json
from pathlib import Path
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from stage_f.coupling import HolonTree
from tests import random_orders, random_causal


def run(seed):
    calls, observations = [], []
    original_round, play = HolonTree.run_round, random_orders.play

    def traced(self, rnd, inputs, *args, **kwargs):
        report = original_round(self, rnd, inputs, *args, **kwargs)
        calls.append((rnd, tuple(sorted(
            (n, r.panel_order_applied, str(r.delivered_total), str(r.kept_back), str(r.exception_cost),
             tuple((e, str(v.preservation)) for e, v in sorted(r.awards.items())),
             str(r.record.payload.get("preservation_transfers")),
             tuple(sorted((loss, str(self.loss_usage(loss))) for loss in self.losses)))
            for n, r in report.nodes.items()))))
        return report

    def collect(i):
        result = play(i)
        observations.append(result)
        return result

    HolonTree.run_round, random_orders.play = traced, collect
    try:
        causal_errors, causal = random_causal.check(seed)
        (play_errors, regular), = observations
        more_errors, more = random_orders.compete(seed)
    finally:
        HolonTree.run_round, random_orders.play = original_round, play
    errors = play_errors + more_errors
    digest = hashlib.sha256(repr(calls).encode()).hexdigest()
    return (len(errors),len(calls),digest), errors, regular+more, causal_errors, causal


def main():
    outfile = Path(sys.argv[1])
    count = int(sys.argv[2]) if len(sys.argv)>2 else 3000
    workers = int(sys.argv[3]) if len(sys.argv)>3 else 3
    orders, findings, rows = Counter(), Counter(), {}
    bad = causal_bad = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, (row, errors, regular, problems, causal) in enumerate(pool.map(run, range(count), chunksize=10)):
            orders.update(regular)
            findings.update(causal)
            rows[i] = row
            if errors or problems:
                print(i, errors, problems, flush=True)
                bad += bool(errors)
                causal_bad += bool(problems)
            if (i+1)%250 == 0:
                print(i+1, 'done', flush=True)
    outfile.write_text(json.dumps(rows))
    print(f'trees with a broken rule: {bad} of {count}', dict(sorted(orders.items())))
    print(f'trees with a causal finding that failed a check: {causal_bad} of {count}', dict(sorted(findings.items())))
    return int(bool(bad or causal_bad))


if __name__ == '__main__':
    sys.exit(main())
