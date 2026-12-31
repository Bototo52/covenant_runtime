"""What it might cost to preserve a stopped agent for 10, 50 or 100 years.

    python cost_model.py          writes results.json and README.md

Every price comes from prices.json, with its source. Everything in ASSUMPTIONS is a guess,
not a measurement. Money is in today's dollars: rates of return and price changes are real,
which means after inflation.
"""
import json
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRICES = json.loads((HERE / "prices.json").read_text(encoding="utf-8"))
MEASURED = json.loads((HERE / "measured.json").read_text(encoding="utf-8"))

CASES = ("low", "mid", "high")
HORIZONS = (10, 50, 100)
RETURNS = (0.0, 0.02, 0.04)
PATHS = 4000
SEED = 20261231
STARTS_AT = "aws_deep_archive"   # the agent runs with this company, so copies elsewhere pay its egress
MODEL_GB = 140            # 70 billion numbers at two bytes each
OBJECT_GB = 5             # large files are stored in pieces of at most this size

# Guesses. low / mid / high.
ASSUMPTIONS = {
    "restore tests a year, for each copy": (1, 4, 4),
    "tests send the data outside the provider": (False, False, True),
    "agents that share one encryption key": (1000, 100, 1),
    "years between moves to a new format or provider": (10, 10, 10),
    "technical hours for each agent at each move": (0.01, 0.1, 1),
    "times a year the model is loaded to see that it still runs": (1, 1, 4),
    "hours for each such load": (0.5, 1, 2),
    "Advocate hours a year": (1, 3, 8),
    "Board hours a year, all members together": (1, 3, 12),
}
# How the future might go. Each possible future draws its own long-term trends. Storage and
# computing prices move apart from each other, each with its own trend and its own shocks.
# The price of a key stays flat.
FUTURE = {
    "storage or computing price trend a year": (-0.08, 0.02),
    "ordinary yearly wobble": 0.10,
    "chance of a price shock in any year": 0.05,
    "shock multiplies prices by": 2.0,        # disks did this from July 2025 to December 2026
    "share of a shock left after a year": 0.5,
    "pay trend a year": (0.0, 0.015),
}
# Two copies with two different companies.
PAIRS = {
    "archive": ("aws_deep_archive", "google_archive"),
    "always readable": ("backblaze_b2", "aws_deep_archive"),
}
# own: GB that belong to this agent alone. shared_by: agents that need the same 140 GB model.
AGENTS = {
    "A. Memories only": {"own": 0.01, "shared_by": None},
    "B. Memories and a small add-on": {"own": 1.0, "shared_by": None},
    "C. B, plus a model 1,000 agents need": {"own": 1.0, "shared_by": 1000},
    "D. The last agent that needs the model": {"own": 1.0, "shared_by": 1},
}


def assumed(name, case):
    return ASSUMPTIONS[name][CASES.index(case)]


def pieces(gb):
    return max(1, math.ceil(gb / OBJECT_GB))


def read_cost(provider, gb, outside):
    """Reading one copy back in full, once."""
    p = PRICES["providers"][provider]
    cost = gb * p["retrieval_gb"] + pieces(gb) * p["restore_per_1000"] / 1000
    cost += gb * p["staging_gb_month"] * 12 / 365            # restored data waits one day
    return cost + (gb * p["egress_gb"] if outside else 0)


def write_cost(provider, gb):
    return pieces(gb) * PRICES["providers"][provider]["write_per_1000"] / 1000


def stored(provider, gb):
    """A year of storage, with the provider's extra space for each piece."""
    p = PRICES["providers"][provider]
    return (gb + pieces(gb) * p["overhead_kb"] / 1e6) * p["storage_gb_month"] * 12


def left_early(provider, gb, years):
    """Some archives charge for a minimum time, even if the data leaves sooner."""
    unused = max(0, PRICES["providers"][provider]["minimum_days"] / 365 - years)
    return unused * stored(provider, gb)


def bytes_cost(pair, gb, case):
    """Yearly costs that depend on size, for two copies."""
    outside = assumed("tests send the data outside the provider", case)
    tests = assumed("restore tests a year, for each copy", case)
    years = assumed("years between moves to a new format or provider", case)
    # A move reads one copy out and writes two new ones.
    move = min(read_cost(p, gb, True) for p in pair) + sum(write_cost(p, gb) for p in pair)
    move += sum(left_early(p, gb, years) for p in pair)
    return {"storage": sum(stored(p, gb) for p in pair),
            "restore tests": tests * sum(read_cost(p, gb, outside) for p in pair),
            "moves": move / years}


def yearly(agent, case, pair_name):
    """What one agent costs in a year, by kind."""
    pair, spec = PAIRS[pair_name], AGENTS[agent]
    cost = bytes_cost(pair, spec["own"], case)
    cost["keys"] = 2 * 12 * PRICES["key_month"]["value"] / assumed(
        "agents that share one encryption key", case)
    cost["running the model"] = 0.0
    if spec["shared_by"]:
        for kind, amount in bytes_cost(pair, MODEL_GB, case).items():
            cost[kind] += amount / spec["shared_by"]
        cards = math.ceil(MODEL_GB / PRICES["gpu_hour"]["gb"])
        cost["running the model"] = (
            assumed("times a year the model is loaded to see that it still runs", case)
            * assumed("hours for each such load", case)
            * cards * PRICES["gpu_hour"][case] / spec["shared_by"])
    pay = PRICES["person_hour"][case]
    cost["technical work"] = pay * assumed("technical hours for each agent at each move", case) / assumed(
        "years between moves to a new format or provider", case)
    cost["Advocate and Board"] = pay * (
        assumed("Advocate hours a year", case) + assumed("Board hours a year, all members together", case))
    return cost


def best_pair(agent, case):
    return min(PAIRS, key=lambda name: storage_only(yearly(agent, case, name)))


def storage_only(cost):
    return sum(v for k, v in cost.items() if k != "Advocate and Board")


def complete(cost):
    return sum(cost.values())


def setup(agent, case):
    """One time: sending the copies out from where the agent runs. A shared model is split."""
    pair, spec = PAIRS[best_pair(agent, case)], AGENTS[agent]
    egress = PRICES["providers"][STARTS_AT]["egress_gb"]

    def send(gb):
        return sum(write_cost(p, gb) + (gb * egress if p != STARTS_AT else 0) for p in pair)
    return send(spec["own"]) + (send(MODEL_GB) / spec["shared_by"] if spec["shared_by"] else 0)


def flat_factor(years, rate):
    """Today's lump sum that pays 1 at the end of each year, if prices stay flat."""
    return years if rate == 0 else (1 - (1 + rate) ** -years) / rate


def price_path(rng):
    """Price in each year of one possible future, where today is 1.

    The wobble must not raise the average price by itself. exp() of a random step does that by
    half its variance a year, so that much is taken off. Version 0.1 missed this.
    """
    trend = rng.uniform(*FUTURE["storage or computing price trend a year"])
    wobble = FUTURE["ordinary yearly wobble"]
    level = shock = 0.0
    for _ in range(max(HORIZONS)):
        level += trend + rng.gauss(0, wobble) - wobble ** 2 / 2
        shock *= FUTURE["share of a shock left after a year"]
        if rng.random() < FUTURE["chance of a price shock in any year"]:
            shock += math.log(FUTURE["shock multiplies prices by"])
        yield math.exp(level + shock)


# Which price each kind of cost follows. Everything else follows pay.
FOLLOWS = {"storage": "storage", "restore tests": "storage", "moves": "storage",
           "running the model": "computing", "keys": "flat"}
PRICE_KINDS = ("storage", "computing", "flat", "pay")


def futures(seed=SEED, paths=PATHS):
    """{(years, rate): [{kind: today's cost of paying 1 a year}, ...]}, one entry for each future."""
    rng, out = random.Random(seed), {(y, r): [] for y in HORIZONS for r in RETURNS}
    for _ in range(paths):
        pay_trend = rng.uniform(*FUTURE["pay trend a year"])
        sums = {r: dict.fromkeys(PRICE_KINDS, 0.0) for r in RETURNS}
        for year, (storage, computing) in enumerate(zip(list(price_path(rng)), list(price_path(rng))), 1):
            for rate in RETURNS:
                discount = (1 + rate) ** -year
                for kind, price in zip(PRICE_KINDS, (storage, computing, 1.0, (1 + pay_trend) ** year)):
                    sums[rate][kind] += price * discount
            if year in HORIZONS:
                for rate in RETURNS:
                    out[year, rate].append(dict(sums[rate]))
    return out


def by_price(cost, review_share):
    """A year's costs, added up by the price they follow. Reviews count only at `review_share`."""
    out = dict.fromkeys(PRICE_KINDS, 0.0)
    for kind, amount in cost.items():
        out[FOLLOWS.get(kind, "pay")] += amount * (review_share if kind == "Advocate and Board" else 1)
    return out


def one_payment(agent, case, future, review_share, share_of_futures):
    """Paid once, today, and enough in this share of the futures."""
    cost = by_price(yearly(agent, case, best_pair(agent, case)), review_share)
    return setup(agent, case) + percentile(
        [sum(amount * sums[kind] for kind, amount in cost.items()) for sums in future], share_of_futures)


def percentile(values, share):
    values = sorted(values)
    return values[min(len(values) - 1, int(share * len(values)))]


def lump_sums(agent, case, paths):
    """`usual` is enough in half of the futures, `safe` in 19 of 20."""
    flat = storage_only(yearly(agent, case, best_pair(agent, case)))
    reviews = yearly(agent, case, best_pair(agent, case))["Advocate and Board"]
    return {f"{years} years at {rate:.0%}": {
        name: {"flat prices": setup(agent, case) + (flat + share * reviews) * flat_factor(years, rate),
               "usual": one_payment(agent, case, future, share, 0.5),
               "safe": one_payment(agent, case, future, share, 0.95)}
        for name, share in (("storage only", 0), ("complete", 1))}
        for (years, rate), future in paths.items()}


# (a longest gap in years or None, the share picked at random each year)
REVIEWED = {
    "Every agent, every year": (1, 0),
    "Every agent once in 10 years, plus 1 in 100 at random": (10, 0.01),
    "Every agent once in 10 years": (10, 0),
    "Every agent once in 25 years": (25, 0),
    "1 in 10 at random, no longest gap": (None, 0.1),
    "1 in 100 at random, no longest gap": (None, 0.01),
}
SUGGESTED = "Every agent once in 10 years, plus 1 in 100 at random"


def reviews_a_year(name):
    gap, at_random = REVIEWED[name]
    return (1 / gap if gap else 0) + at_random


def never_reviewed(name, years=100):
    """The chance that nobody ever reviews an agent in this time."""
    gap, at_random = REVIEWED[name]
    return 0.0 if gap and gap <= years else (1 - at_random) ** years


def review_choices(paths):
    """The middle case for agent B, if people review only some stored agents each year."""
    agent = "B. Memories and a small add-on"
    cost = yearly(agent, "mid", best_pair(agent, "mid"))
    return {name: {
        "a year": sum(by_price(cost, reviews_a_year(name)).values()),
        "one payment, 100 years at 2%, safe": one_payment(
            agent, "mid", paths[100, 0.02], reviews_a_year(name), 0.95),
        "never reviewed in 100 years": never_reviewed(name)} for name in REVIEWED}


def possible_limits(paths):
    """The cautious figure for 100 years at 2%, for every case and not only the middle one."""
    return {agent: {name: {case: one_payment(agent, case, paths[100, 0.02], share, 0.95) for case in CASES}
                    for name, share in (("storage only", 0), ("with routine reviews", reviews_a_year(SUGGESTED)))}
            for agent in AGENTS}


def own_tape():
    """How much data makes it cheaper for the commons to run its own tapes? Two copies, both
    tested four times a year: one in a rented rack, one in a vault."""
    h = PRICES["own_hardware"]
    cloud = min(sum(bytes_cost(pair, 1000, "mid").values()) for pair in PAIRS.values())
    tapes = 2 * h["tape_cartridge"] / h["tape_cartridge_tb"] / 10      # replaced every 10 years
    fixed = {"drives": 2 * h["tape_drive"] / 7,                        # one in use, one spare, 7 years
             "server": h["server"] / 5,                                # 5 years
             "rack space": 12 * h["rack_space_month"],
             "vault and trips": 12 * (h["vault_month"] + h["vault_trips_month"])}
    equipment = sum(fixed.values())
    work = 100 * PRICES["person_hour"]["mid"]                          # 100 hours of work a year
    return {"cloud with tests, per TB a year": cloud, "tapes, per TB a year": tapes, "a year, any size": fixed,
            "break-even TB, equipment and fees": equipment / (cloud - tapes),
            "break-even TB, with 100 hours of work a year": (equipment + work) / (cloud - tapes)}


def rounded(value):
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    return round(value, 6) if isinstance(value, float) else value


def results():
    paths = futures()
    agents = {}
    for agent in AGENTS:
        agents[agent] = {}
        for case in CASES:
            pair = best_pair(agent, case)
            cost = yearly(agent, case, pair)
            agents[agent][case] = {
                "copies kept with": [PRICES["providers"][p]["name"] for p in PAIRS[pair]],
                "a year": cost, "storage only, a year": storage_only(cost),
                "complete, a year": complete(cost), "to begin": setup(agent, case),
                "lump sum": lump_sums(agent, case, paths)}
    seconds = MODEL_GB / MEASURED["gb_per_second"]
    return rounded({"agents": agents, "reviews": review_choices(paths),
                    "possible limits": possible_limits(paths), "own tape": own_tape(),
                    "minutes to check a 140 GB copy here": seconds / 60})


def money(value):
    if value < 0.01:
        return "under 1¢"
    if value < 1:
        return f"{value * 100:.0f}¢"
    return f"${value:,.2f}" if value < 100 else f"${round(value, -1 if value < 10000 else -2):,.0f}"


def percent(share):
    return "none" if share == 0 else "under 1%" if share < 0.01 else f"{share:.0%}"


def tables(r):
    """The numbers in README.md, between its two markers."""
    out = ["### What one agent costs in a year", "",
           "| Agent | Storage only: low | mid | high | With Advocate and Board: low | mid | high |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for agent, cases in r["agents"].items():
        out.append("| " + " | ".join([agent, *(money(cases[c]["storage only, a year"]) for c in CASES),
                                      *(money(cases[c]["complete, a year"]) for c in CASES)]) + " |")
    kinds = list(next(iter(r["agents"].values()))["mid"]["a year"])
    out += ["", "### Where the money goes, a year, middle case", "",
            "| Agent | " + " | ".join(k[0].upper() + k[1:] for k in kinds) + " |",
            "| --- |" + " --- |" * len(kinds)]
    for agent, cases in r["agents"].items():
        out.append("| " + " | ".join([agent, *(money(v) if v else "none"
                                               for v in cases["mid"]["a year"].values())]) + " |")
    for name, title in (("storage only", "storage only"), ("complete", "with Advocate and Board")):
        out += ["", f"### One payment today, {title}, middle case", "",
                "Enough in half of the futures tried, then in 19 out of 20.", "",
                "| Agent | " + " | ".join(f"{y} years at {x:.0%}" for y in HORIZONS for x in RETURNS) + " |",
                "| --- |" + " --- |" * (len(HORIZONS) * len(RETURNS))]
        for agent, cases in r["agents"].items():
            cells = [cases["mid"]["lump sum"][f"{y} years at {x:.0%}"][name] for y in HORIZONS for x in RETURNS]
            out.append("| " + " | ".join([agent, *(f"{money(c['usual'])} to {money(c['safe'])}"
                                                   for c in cells)]) + " |")
    out += ["", "### If people review only some agents each year", "",
            "Agent B, middle case. Every copy is still tested automatically.", "",
            "| Reviewed by an Advocate and a Board | A year | One payment for 100 years at 2%, enough in 19 of 20 futures "
            "| Chance that nobody ever reviews an agent in 100 years |",
            "| --- | --- | --- | --- |"]
    out += [f"| {name} | {money(row['a year'])} | {money(row['one payment, 100 years at 2%, safe'])} "
            f"| {percent(row['never reviewed in 100 years'])} |" for name, row in r["reviews"].items()]
    out += ["", "### How much the guesses matter", "",
            "One payment for 100 years at 2%, enough in 19 of 20 futures. Routine reviews are every agent once in "
            "10 years, plus 1 in 100 at random.", "",
            "| Agent | Storage only: low | mid | high | With routine reviews: low | mid | high |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    out += ["| " + " | ".join([agent, *(money(v) for row in rows.values() for v in row.values())]) + " |"
            for agent, rows in r["possible limits"].items()]
    return "\n".join(out)


START, END = "<!-- numbers: written by cost_model.py -->", "<!-- end of numbers -->"


def main():
    r = results()
    (HERE / "results.json").write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    page = HERE / "README.md"
    text = page.read_text(encoding="utf-8")
    before, rest = text.split(START)
    page.write_text(before + START + "\n\n" + tables(r) + "\n\n" + END + rest.split(END)[1], encoding="utf-8")
    print(tables(r))
    print(json.dumps(r["own tape"], indent=1), r["minutes to check a 140 GB copy here"])


if __name__ == "__main__":
    sys.exit(main())
