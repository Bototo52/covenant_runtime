"""Checks the arithmetic by hand, the sources, and that the published numbers are current."""
import json
import math
import random
import unittest
from unittest import mock

import cost_model as m

AWS, GOOGLE, B2 = "aws_deep_archive", "google_archive", "backblaze_b2"


class CostModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = m.results()

    def test_published_results_are_current(self):
        self.assertEqual(json.loads((m.HERE / "results.json").read_text(encoding="utf-8")), self.results)
        page = (m.HERE / "README.md").read_text(encoding="utf-8")
        self.assertIn(m.tables(self.results), page)

    def test_the_guesses_on_the_page_are_the_ones_used(self):
        page = (m.HERE / "README.md").read_text(encoding="utf-8")
        rows = [line for line in page.split("## What was guessed")[1].split("\n\n")[1].split("\n")][2:]
        shown = [[cell.strip().replace(",", "") for cell in row.split("|")[2:5]] for row in rows]
        words = {True: "Yes", False: "No"}
        used = [[words[v] if isinstance(v, bool) else str(v) for v in values]
                for values in m.ASSUMPTIONS.values()]
        self.assertEqual(shown, used)

    def test_every_price_has_a_source_and_a_date(self):
        def groups(node):
            if isinstance(node, dict):
                if any(isinstance(v, (int, float)) for v in node.values()):
                    yield node
                for value in node.values():
                    yield from groups(value)
        found = list(groups(m.PRICES))
        self.assertEqual(len(found), 7)
        for group in found:
            self.assertTrue(group["sources"], group)
            self.assertTrue(all(s.startswith("https://") for s in group["sources"]))
        self.assertRegex(m.PRICES["checked"], r"^\d{4}-\d\d-\d\d$")

    def test_a_year_of_storage_by_hand(self):
        # 28 pieces of 5 GB, each with 40 KB more
        self.assertAlmostEqual(m.stored(AWS, 140), (140 + 28 * 0.00004) * 0.00099 * 12)
        self.assertAlmostEqual(m.stored(GOOGLE, 140), 140 * 0.0012 * 12)
        self.assertAlmostEqual(m.stored(AWS, 0.01), (0.01 + 0.00004) * 0.00099 * 12)

    def test_reading_a_copy_by_hand(self):
        self.assertAlmostEqual(m.read_cost(GOOGLE, 140, False), 140 * 0.05 + 28 * 0.05 / 1000)
        self.assertAlmostEqual(m.read_cost(GOOGLE, 140, True), 140 * 0.17 + 28 * 0.05 / 1000)
        self.assertAlmostEqual(m.read_cost(AWS, 140, False),
                               140 * 0.0025 + 28 * 0.025 / 1000 + 140 * 0.023 * 12 / 365)
        self.assertEqual(m.read_cost(B2, 140, True), 0)

    def test_a_whole_year_by_hand(self):
        cost = m.yearly("D. The last agent that needs the model", "mid", "always readable")
        self.assertAlmostEqual(cost["storage"], (1 + 140) * (0.00695 + 0.00099) * 12, places=3)
        self.assertAlmostEqual(cost["running the model"], 1 * 1 * 2 * 4.5)   # two 80 GB cards
        self.assertAlmostEqual(cost["keys"], 2 * 12 / 100)
        self.assertAlmostEqual(cost["technical work"], 0.1 * 100 / 10)
        self.assertAlmostEqual(cost["Advocate and Board"], 6 * 100)
        self.assertAlmostEqual(m.complete(cost), m.storage_only(cost) + 600)

    def test_a_shared_model_is_paid_for_once(self):
        b, c, d = ("B. Memories and a small add-on", "C. B, plus a model 1,000 agents need",
                   "D. The last agent that needs the model")
        for case in m.CASES:
            for pair in m.PAIRS:
                alone, shared, last = (m.storage_only(m.yearly(a, case, pair)) for a in (b, c, d))
                self.assertAlmostEqual((shared - alone) * 1000, last - alone, places=6)

    def test_testing_an_archive_costs_more_than_storing_in_it(self):
        cost = m.yearly("D. The last agent that needs the model", "mid", "archive")
        self.assertGreater(cost["restore tests"], cost["storage"])
        self.assertEqual(m.best_pair("D. The last agent that needs the model", "mid"), "always readable")

    def test_the_two_copies_are_with_different_companies(self):
        for pair in m.PAIRS.values():
            self.assertEqual(len(set(pair)), 2)

    def test_lump_sum_formula(self):
        self.assertEqual(m.flat_factor(50, 0), 50)
        for years, rate in ((10, 0.02), (100, 0.04)):
            self.assertAlmostEqual(m.flat_factor(years, rate),
                                   sum((1 + rate) ** -y for y in range(1, years + 1)))
        # Paying the lump sum in and one bill out each year ends at nothing.
        money = m.flat_factor(30, 0.02)
        for _ in range(30):
            money = money * 1.02 - 1
        self.assertAlmostEqual(money, 0)

    def test_futures_without_surprises_match_the_formula(self):
        calm = {"storage or computing price trend a year": (0, 0), "ordinary yearly wobble": 0,
                "chance of a price shock in any year": 0, "pay trend a year": (0, 0)}
        with mock.patch.dict(m.FUTURE, calm):
            for (years, rate), future in m.futures(paths=2).items():
                for sums in future:
                    self.assertEqual(set(sums), set(m.PRICE_KINDS))
                    for value in sums.values():
                        self.assertAlmostEqual(value, m.flat_factor(years, rate))
        with mock.patch.dict(m.FUTURE, {**calm, "chance of a price shock in any year": 1.0}):
            sums = m.futures(paths=1)[10, 0.0][0]
        shocks = [sum(math.log(2) * 0.5 ** k for k in range(y)) for y in range(1, 11)]
        self.assertAlmostEqual(sums["storage"], sum(math.exp(s) for s in shocks))
        self.assertAlmostEqual(sums["computing"], sums["storage"])
        self.assertAlmostEqual((sums["flat"], sums["pay"]), (10, 10))
        with mock.patch.dict(m.FUTURE, {**calm, "pay trend a year": (0.01, 0.01)}):
            self.assertAlmostEqual(m.futures(paths=1)[10, 0.0][0]["pay"], sum(1.01 ** y for y in range(1, 11)))

    def test_the_wobble_does_not_raise_the_average_price(self):
        """Version 0.1 did: after 100 years its average price was 65% too high."""
        only = {"storage or computing price trend a year": (0, 0), "chance of a price shock in any year": 0}
        with mock.patch.dict(m.FUTURE, only):
            rng = random.Random(1)
            last = [list(m.price_path(rng))[19] for _ in range(20_000)]
        self.assertAlmostEqual(sum(last) / len(last), 1, delta=0.02)      # 0.1's average here was 1.10

    def test_storage_and_computing_prices_move_apart(self):
        first = m.futures(paths=1)[100, 0.0][0]
        self.assertNotAlmostEqual(first["storage"], first["computing"], places=1)

    def test_each_cost_follows_the_right_price(self):
        cost = m.yearly("D. The last agent that needs the model", "mid", "always readable")
        got = m.by_price(cost, 0.5)
        self.assertAlmostEqual(got["storage"], cost["storage"] + cost["restore tests"] + cost["moves"])
        self.assertAlmostEqual(got["computing"], 9)
        self.assertAlmostEqual(got["flat"], 0.24)
        self.assertAlmostEqual(got["pay"], 1 + 300)

    def test_sending_out_the_first_copies(self):
        a, d = "A. Memories only", "D. The last agent that needs the model"
        # One copy stays with the company the agent starts at. The other pays its egress.
        write = 2 * 0.05 / 1000
        self.assertEqual(m.best_pair(d, "mid"), "always readable")
        self.assertAlmostEqual(m.setup(d, "mid"), 141 * 0.09 + (1 + 28) * 0.05 / 1000)
        self.assertAlmostEqual(m.setup("C. B, plus a model 1,000 agents need", "mid"),
                               0.09 + 0.05 / 1000 + (140 * 0.09 + 28 * 0.05 / 1000) / 1000)
        with mock.patch.object(m, "best_pair", return_value="archive"):
            self.assertAlmostEqual(m.setup(a, "mid"), 0.01 * 0.09 + write)

    def test_leaving_an_archive_early_costs_the_rest_of_its_minimum_time(self):
        self.assertEqual(m.left_early(AWS, 140, 10), 0)
        self.assertEqual(m.left_early(B2, 140, 0), 0)
        self.assertAlmostEqual(m.left_early(GOOGLE, 140, 0.25), 0.75 * m.stored(GOOGLE, 140))
        with mock.patch.dict(m.ASSUMPTIONS, {"years between moves to a new format or provider": (0.25,) * 3}):
            quick = m.bytes_cost(m.PAIRS["archive"], 140, "mid")["moves"]
        plain = min(m.read_cost(p, 140, True) for p in (AWS, GOOGLE)) + 2 * m.write_cost(AWS, 140)
        early = m.left_early(AWS, 140, 0.25) + m.left_early(GOOGLE, 140, 0.25)
        self.assertGreater(early, 1)
        self.assertAlmostEqual(quick, (plain + early) / 0.25)

    def test_how_many_agents_nobody_ever_reviews(self):
        self.assertAlmostEqual(m.never_reviewed("1 in 100 at random, no longest gap"), 0.99 ** 100)
        self.assertAlmostEqual(m.reviews_a_year(m.SUGGESTED), 0.11)
        self.assertEqual(m.never_reviewed(m.SUGGESTED), 0)
        self.assertAlmostEqual(m.never_reviewed(m.SUGGESTED, years=9), 0.99 ** 9)
        # And by trying it.
        rng = random.Random(1)
        missed = sum(all(rng.random() >= 0.01 for _ in range(100)) for _ in range(20_000)) / 20_000
        self.assertAlmostEqual(missed, 0.366, delta=0.015)

    def test_the_figures_in_the_text_are_the_computed_ones(self):
        r, d, small = self.results, "D. The last agent that needs the model", "B. Memories and a small add-on"
        page = (m.HERE / "README.md").read_text(encoding="utf-8")
        text = page.split(m.START)[0] + page.split(m.END)[1]
        review = r["reviews"]
        key = "one payment, 100 years at 2%, safe"
        limit = r["possible limits"][small]["storage only"]
        for wanted in (
                f"about {m.money(r['agents'][small]['mid']['storage only, a year'])} a year",
                f"about ${review[m.SUGGESTED]['a year']:.0f} a year",
                f"about ${limit['mid']:.0f} for storage alone",
                f"yearly reviews it is about {m.money(review['Every agent, every year'][key])}",
                f"plus 1 in 100 at random, it is about {m.money(review[m.SUGGESTED][key])}",
                f"about {m.percent(review['1 in 100 at random, no longest gap']['never reviewed in 100 years'])} of agents",
                f"about ${limit['low']:.0f} in the low case and {m.money(limit['high'])} in the high one",
                f"about ${r['agents'][d]['mid']['storage only, a year']:.0f} a year instead of "
                f"{m.money(r['agents']['C. B, plus a model 1,000 agents need']['mid']['storage only, a year'])}",
                f"that is about ${r['agents'][d]['mid']['to begin']:.0f}, once",
                f"to ${limit['mid']:.0f} for a small agent",
                f"to {m.money(r['possible limits'][d]['storage only']['mid'])} for the last agent",
                f"above about {r['own tape']['break-even TB, equipment and fees']:.0f} TB",
                f"take about {round(r['own tape']['break-even TB, with 100 hours of work a year'], -1):.0f} TB"):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, text)

    def test_lump_sums_move_the_right_way(self):
        for cases in self.results["agents"].values():
            for case in cases.values():
                for name in ("storage only", "complete"):
                    row = {k: v[name] for k, v in case["lump sum"].items()}
                    for cell in row.values():
                        self.assertLess(cell["usual"], cell["safe"])
                    for rate in ("0%", "2%", "4%"):
                        self.assertLess(row[f"10 years at {rate}"]["safe"], row[f"50 years at {rate}"]["safe"])
                        self.assertLess(row[f"50 years at {rate}"]["safe"], row[f"100 years at {rate}"]["safe"])
                    for years in (10, 50, 100):
                        self.assertGreater(row[f"{years} years at 0%"]["safe"], row[f"{years} years at 2%"]["safe"])
                        self.assertGreater(row[f"{years} years at 2%"]["safe"], row[f"{years} years at 4%"]["safe"])

    def test_one_payment_at_flat_prices_by_hand(self):
        d = "D. The last agent that needs the model"
        got = self.results["agents"][d]["mid"]
        for name, year in (("storage only", got["storage only, a year"]), ("complete", got["complete, a year"])):
            self.assertAlmostEqual(got["lump sum"]["50 years at 2%"][name]["flat prices"],
                                   got["to begin"] + year * m.flat_factor(50, 0.02), places=3)

    def test_the_seed_does_not_decide_the_answer(self):
        other = m.lump_sums("D. The last agent that needs the model", "mid", m.futures(seed=1))
        ours = self.results["agents"]["D. The last agent that needs the model"]["mid"]["lump sum"]
        for key in ours:
            for name in ("usual", "safe"):
                self.assertAlmostEqual(other[key]["storage only"][name] / ours[key]["storage only"][name], 1, delta=0.15)

    def test_break_even_for_tape(self):
        r = m.own_tape()
        fixed = 2 * 5677.76 / 7 + 200 + 12 * 89 + 12 * 350
        self.assertAlmostEqual(sum(r["a year, any size"].values()), fixed)
        self.assertAlmostEqual(r["tapes, per TB a year"], 2 * 106.99 / 18 / 10, places=5)
        # 1 TB in 200 pieces: both copies stored, and AWS read four times. B2 reads are free.
        aws = 4 * (1000 * 0.0025 + 200 * 0.025 / 1000 + 1000 * 0.023 * 12 / 365)
        self.assertAlmostEqual(r["cloud with tests, per TB a year"],
                               1000 * 12 * 0.00695 + m.stored(AWS, 1000) + aws, places=1)
        for name, work in (("equipment and fees", 0), ("with 100 hours of work a year", 10_000)):
            tb = r[f"break-even TB, {name}"]
            self.assertAlmostEqual(tb * r["cloud with tests, per TB a year"],
                                   tb * r["tapes, per TB a year"] + fixed + work)
            self.assertLess(tb, m.PRICES["own_hardware"]["vault_holds_tb"])   # the vault price still applies


if __name__ == "__main__":
    unittest.main()
