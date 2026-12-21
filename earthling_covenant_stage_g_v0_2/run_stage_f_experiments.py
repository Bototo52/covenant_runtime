"""Regenerate evidence/stage_f_counterfactual.csv and print the summary used in the README."""
from __future__ import annotations

import csv
from dataclasses import fields
from fractions import Fraction
from pathlib import Path

from stage_f.experiments import ARMS, Outcome, matched_run, review_schedules, spaced_schedules


def main() -> None:
    review, spaced = review_schedules(), spaced_schedules()
    runs = [matched_run(s) for s in review + spaced]
    names = [f.name for f in fields(Outcome)] + ["agency_service"]

    def show(v):
        if isinstance(v, Fraction):
            return f"{float(v):.9f}"
        if isinstance(v, tuple):
            return " ".join(f"{q}@{t}" for t, q in v)
        return "" if v is None else v

    with Path("evidence/stage_f_counterfactual.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["losses_at_round" if n == "schedule" else n for n in names])
        for r in runs:
            for o in r.values():
                w.writerow([show(getattr(o, n)) for n in names])
    print(f"{len(runs)} schedules x {len(ARMS)} arms, 600 rounds each, 100 live and 16 reserve units for every arm")
    print(f"{'arm':24}{'emptied':>9}{'P short':>9}{'below floor':>13}{'mean P':>10}{'mean agency':>13}")
    for arm in ARMS:
        o = [r[arm] for r in runs]
        mean = lambda g: float(sum(map(g, o), Fraction(0)) / len(o))
        print(f"{arm:24}{sum(x.first_zero_round is not None for x in o):>9}{sum(x.short_rounds > 0 for x in o):>9}"
              f"{sum(x.minimum_stock < 20 for x in o):>13}{mean(lambda x: x.preservation):>10.1f}"
              f"{mean(lambda x: x.agency_service):>13.1f}")


if __name__ == "__main__":
    main()
