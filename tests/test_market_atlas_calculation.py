"""Offline, synthetic tests for the Market Atlas research calculations."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from research.market_atlas import projection, quarterly

try:
    import numpy as np
except ImportError:
    np = None


def groups(*rows, rho=0.20):
    return [
        {
            "i": i,
            "m": list(members),
            "r": rho,
            "rival": (i + 1) % len(rows),
            "input": [],
            "output": [],
            "event": None,
            "track": i + 1,
            "prev": None,
            "next": None,
            "match": None,
            "validation": None,
        }
        for i, members in enumerate(rows)
    ]


class MarketAtlasIdentityTests(unittest.TestCase):
    def test_inheritance_is_bilateral_and_accepts_exactly_sixty_percent(self):
        for n, expected in [(5, None), (6, 0), (7, 0)]:
            old = groups(range(10))
            new = groups([*range(n), *range(10, 20 - n)])
            quarterly.link_groups(old, new)
            self.assertEqual(old[0]["next"], expected)
            self.assertEqual(new[0]["prev"], expected)
        old, new = groups(range(10)), groups(range(17))
        quarterly.link_groups(old, new)
        self.assertIsNone(new[0]["prev"])

    def test_a_second_major_link_overrides_the_id_at_the_exact_boundary(self):
        # 5/20 is material only when both group correlations clear the threshold.
        for rho, expected in [(0.19999, 0), (0.20, None)]:
            old = groups(range(20))
            new = groups(range(15), range(15, 20), rho=rho)
            quarterly.link_groups(old, new)
            self.assertEqual(old[0]["next"], expected)
            self.assertEqual(new[0]["event"], "split" if expected is None else None)
        old, new = groups(range(21)), groups(range(16), range(16, 21))
        quarterly.link_groups(old, new)
        self.assertIsNone(new[0]["event"])
        self.assertEqual(new[0]["prev"], 0)

    def test_split_and_merger_can_coincide(self):
        old = groups(range(10), range(10, 20))
        new = groups([*range(5), *range(10, 20)], range(5, 10))
        quarterly.link_groups(old, new)
        self.assertEqual([g["event"] for g in new], ["both", "split"])
        self.assertTrue(all(g["prev"] is None for g in new))

    def test_unobserved_members_prevent_new_candidate(self):
        prior = groups([1, 2], [3, 4], [5, 6])
        for member, expected in [(5, "birth"), (7, None)]:
            new = groups([1, 2, 3, 4, member])
            quarterly.link_groups(prior, new)
            self.assertEqual(new[0]["event"], expected)

    def test_matching_layers_does_not_change_time_series(self):
        fixed, dynamic = groups(range(10)), groups(range(10))
        quarterly.link_groups(fixed, dynamic, same_day=True)
        self.assertEqual((fixed[0]["match"], dynamic[0]["match"]), (0, 0))
        self.assertIsNone(fixed[0]["next"])
        self.assertIsNone(dynamic[0]["prev"])
        self.assertEqual(dynamic[0]["input"], [])

    def test_duplicate_members_in_partition_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "multiple groups"):
            quarterly.link_groups(groups([1, 2], [2, 3]), groups([1, 2, 3]))

    def test_a_name_change_is_not_a_period_change(self):
        a = ["ABC", "Alpha", 7, 2, "XNYS", "isin", "cusip"]
        b = ["ABC", "Beta", 7, 2, "XNYS", "isin", "cusip"]
        self.assertEqual(projection.key(a), projection.key(b))
        b[3] = 3
        self.assertNotEqual(projection.key(a), projection.key(b))

    def test_reject_archive_before_loading_untrusted_code(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong.tar.gz"
            path.write_bytes(b"never import this file")
            with self.assertRaisesRegex(ValueError, "pinned"):
                quarterly.dynamic_cut(path)


@unittest.skipIf(np is None, "NumPy is needed for residual comparisons")
class MarketAtlasValidationTests(unittest.TestCase):
    def evaluate(self, observed, fixed_match):
        # An existing 10-member group retains 8 in an expanded 13-member group.
        a = groups(range(10), range(10, 20))
        b = groups([*range(8), *range(20, 25)], range(10, 20))
        quarterly.link_groups(a, b)
        a[0]["event"] = "birth"
        b[0]["match"] = 0 if fixed_match else None
        keys = [*range(8), *range(10, 25)]
        first = {"d": "before", "dynamic": a, "fixed": [], "upper": []}
        second = {"d": "after", "dynamic": b, "fixed": [], "upper": [], "keys": keys}
        z = np.asarray([[1.0, 0.0] if k < 10 else [0.0, 1.0] for k in keys])
        z[observed:8] = np.nan  # A full-year return series can be flat in the new quarter.
        quarterly.validate({"snap": [first, second], "stats": {}}, {"test:after": z})
        self.assertIsNone(b[0]["validation"])
        self.assertIsNone(a[0]["validation"]["twice"])
        return a[0]["validation"]

    def test_expansion_keeps_id_but_priority_requires_fixed_confirmation(self):
        for matched in (True, False):
            v = self.evaluate(8, matched)
            self.assertTrue(v["kept"] and v["independent"] and v["extra"])
            self.assertFalse(v["bilateral"])
            self.assertEqual(v["priority"], matched)
            self.assertEqual(v["expansion"], matched)

    def test_insufficient_coverage_withholds_validation_not_id(self):
        v = self.evaluate(7, True)
        self.assertTrue(v["kept"])
        self.assertFalse(v["coverage"] or v["independent"] or v["priority"])
        self.assertIsNone(v["edge"])

    def reorganization(self, prior, now, vectors):
        following = groups(*(g["m"] for g in now))
        quarterly.link_groups(prior, now)
        quarterly.link_groups(now, following)
        dates = [
            {"d": day, "keys": list(range(len(vectors))), "dynamic": layer, "fixed": [], "upper": []}
            for day, layer in zip(("a", "b", "c"), (prior, now, following), strict=True)
        ]
        z = np.array(vectors, dtype=float)
        quarterly.validate({"snap": dates, "stats": {}}, {"test:b": z, "test:c": z})
        return now[0]["validation"]

    def test_sibling_tie_fails_even_when_the_frozen_rival_is_weaker(self):
        old = groups(range(20), range(20, 30))
        now = groups(range(10), range(10, 20), range(20, 30))
        now[0]["rival"] = 2
        v = self.reorganization(old, now, [[1, 0]] * 20 + [[0, 1]] * 10)
        self.assertEqual(now[0]["event"], "split")
        self.assertEqual(v["siblings"], [[1, 1.0]])
        self.assertTrue(v["edge"])
        self.assertFalse(v["independent"])

    def test_merger_requires_positive_corr_across_origins(self):
        for vector, expected in (([0, 1], False), ([1, 0], True)):
            old = groups(range(5), range(5, 10), range(10, 20))
            now = groups(range(10), range(10, 20))
            v = self.reorganization(old, now, [[1, 0]] * 5 + [vector] * 5 + [[-1, 0]] * 10)
            self.assertEqual(now[0]["event"], "merge")
            self.assertTrue(v["edge"])
            self.assertEqual(v["independent"], expected)
