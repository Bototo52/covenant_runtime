"""Checks the arithmetic by hand, the sources, and that the published numbers are current."""
import json
import math
import unittest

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
        saved = dict(m.FUTURE)
        try:
            m.FUTURE.update({"storage price trend a year": (0, 0), "ordinary yearly wobble": 0,
                             "chance of a price shock in any year": 0, "pay trend a year": (0, 0)})
            for (years, rate), sums in m.futures(paths=2).items():
                for storage, pay in sums:
                    self.assertAlmostEqual(storage, m.flat_factor(years, rate))
                    self.assertAlmostEqual(pay, m.flat_factor(years, rate))
            m.FUTURE["chance of a price shock in any year"] = 1.0        # a shock every year
            storage, _ = m.futures(paths=1)[10, 0.0][0]
            shocks = [sum(math.log(2) * 0.5 ** k for k in range(y)) for y in range(1, 11)]
            self.assertAlmostEqual(storage, sum(math.exp(s) for s in shocks))
        finally:
            m.FUTURE.clear()
            m.FUTURE.update(saved)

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

    def test_the_seed_does_not_decide_the_answer(self):
        other = m.lump_sums("D. The last agent that needs the model", "mid", m.futures(seed=1))
        ours = self.results["agents"]["D. The last agent that needs the model"]["mid"]["lump sum"]
        for key in ours:
            for name in ("usual", "safe"):
                self.assertAlmostEqual(other[key]["storage only"][name] / ours[key]["storage only"][name], 1, delta=0.15)

    def test_break_even_for_tape(self):
        r = m.own_tape()
        for name, work in (("equipment only", 0), ("with 100 hours of work a year", 10_000)):
            tb = r[f"break-even TB, {name}"]
            self.assertAlmostEqual(tb * r["cloud, per TB a year"],
                                   tb * r["tapes, per TB a year"] + r["drives a year"] + work)


if __name__ == "__main__":
    unittest.main()
