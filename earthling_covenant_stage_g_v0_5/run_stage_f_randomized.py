"""Parallel replay of the two standard Stage F random suites, in seed order."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import argparse
import sys
from tests import random_orders, random_roles


def orders(seed):
    errors, seen = random_orders.play(seed)
    other, counts = random_orders.compete(seed)
    return errors + other, seen + counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('suite', choices=('orders','roles'))
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    if args.suite == 'orders':
        count, run, label = 3000, orders, 'trees with a broken rule'
    else:
        count, run, label = 4000, random_roles.play, 'histories that broke a rule'
    total, bad = Counter(), 0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for seed, (broken, seen) in enumerate(pool.map(run, range(count), chunksize=10)):
            total += seen
            if broken:
                print(seed, broken, flush=True)
                bad += 1
            if (seed + 1) % 250 == 0:
                print(seed+1, 'completed', file=sys.stderr, flush=True)
    print(f'{label}: {bad} of {count}', dict(sorted(total.items())))
    return int(bool(bad))


if __name__ == '__main__':
    sys.exit(main())
