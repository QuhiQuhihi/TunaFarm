"""Team-only timing selection with temporary journals and generated price histories."""

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import development_workspace as development
from tuna_farm import index_engine, lab_demo, product_ideas, timing_basket


class TimingBasketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.desk = SimpleNamespace(team_home=home, personal=False, idea_path=home / "ideas.sqlite")
        self.folder = home / "study_inputs"
        self.folder.mkdir()
        self.draft = dict(title="테스트 바스켓", investor_value="가설", reference="외부 비교",
                          rule="선별 규칙", counterargument="기각 근거", next_check="후속 검토", save_record=True)
        self.key = product_ideas.submit(self.desk.idea_path, "writer", self.draft)["idea_id"]
        self.form = dict(idea_id=self.key, version="1", experiment_id="study1", save_record=True)
        self.origin = dict(peer_issuer="타사", benchmark_provider="지수 제공사", universe_provider="거래소",
                           universe_id="stocks", universe_kind="equity")
        self.enterContext(patch.object(lab_demo, "ORIGIN", datetime(2020, 1, 1, tzinfo=UTC)))
        self.data = lab_demo.study("other", "종목군", "quality")
        self.data["periods"] = self.data["periods"][:30]
        self.data["idea"].update(as_of=lab_demo.close(30), data_kind="historical")
        self.data["identity"] = self.origin
        self.rules = index_engine.generate(self.data["idea"])
        self.data["methods"] = [self.rules[9], self.rules[7]]  # feasible and infeasible
        self.mid = self.rules[9]["method_id"]

    def write(self, name, data):
        (self.folder / (name + ".json")).write_text(json.dumps(data), encoding="utf-8")

    def register(self):
        self.write("train", self.data)
        return development.submit_study(self.desk, "analyst", {**self.form, "source": "train"})

    def step(self, operation, begin=None, count=4):
        request = {**self.form, "method_id": self.mid, "operation": operation, "reason": "검토 완료"}
        if begin is not None:
            sample = lab_demo.sample_step("study1", operation, begin, count)
            self.write(operation, {**sample, "identity": self.origin})
            request["source"] = operation
        return development.submit_method(self.desk, "analyst", request)["status"]

    def read(self, method_id="", version="1", exp="study1"):
        return timing_basket.read_basket(self.desk, self.key, version, exp, method_id)

    def test_registered_training_costs_and_exact_dates_without_mutation(self):
        def files():
            return {p: p.read_bytes() for p in self.desk.team_home.rglob("*") if p.is_file()}

        self.assertEqual(self.register()["failed"], 1)
        before = files()
        basket = self.read()
        self.assertFalse(basket["issues"])
        self.assertEqual(basket["method_id"], self.mid)
        self.assertEqual(basket["methods"], [self.mid])
        self.assertEqual(basket["experiments"], ["study1"])
        self.assertEqual(basket["dates"], [lab_demo.close(i)[:10] for i in range(31)])
        expected = index_engine.backtest(self.data["idea"], self.rules[9], self.data["periods"])
        level = 100
        for i, row in enumerate(expected["rows"], 1):
            level *= 1 + row["net"]
            self.assertAlmostEqual(basket["levels"][i], level)
        self.assertIn("학습 구간", basket["stage"])
        self.assertIn("등록 후 모의 관측 필요", basket["feasibility"])
        self.assertIn("10.0bp", basket["feasibility_history"]["2020-01-02"])
        self.assertNotIn("2020-01-01", basket["feasibility_history"])
        self.assertNotIn("weights", str(basket))
        self.assertNotIn(self.draft["counterargument"], str(basket))
        self.assertEqual(before, files())
        with self.assertRaises(ValueError):
            self.read(self.rules[7]["method_id"])

    def test_empty_and_private_boundary(self):
        self.assertEqual(self.read(exp="")["experiments"], [])
        self.assertFalse(development._lab_path(self.desk).exists())
        self.register()
        for session in ({"personal": True}, {"team_home": None}):
            with patch.dict(vars(self.desk), session), self.assertRaises(ValueError):
                self.read()
        for exp in ("unknown", "../study1"):
            with self.assertRaises(ValueError):
                self.read(exp=exp)

    def test_choose_experiment_and_method_separately_by_version(self):
        self.data["methods"].append(self.rules[10])
        self.register()
        product_ideas.submit(self.desk.idea_path, "writer", {**self.draft, "idea_id": self.key, "title": "새 안"})
        self.assertEqual(self.read(exp="", version="")["experiments"], [])
        with self.assertRaises(ValueError):
            self.read(version="2")
        self.assertEqual(self.read(exp="")["experiments"], ["study1"])
        selection = self.read()
        self.assertFalse(selection["levels"])
        self.assertEqual(len(selection["methods"]), 2)
        self.assertTrue(self.read(self.mid)["levels"])
        self.step("freeze")
        self.assertEqual(self.read()["method_id"], self.mid)
        with self.assertRaises(ValueError):
            self.read(self.rules[10]["method_id"])
        self.step("retire")
        self.assertFalse(self.read()["levels"])

    def test_changed_missing_or_substituted_training_is_withheld(self):
        self.register()
        for section, value in ((self.data["periods"][0], {"rf": 0}),
                               (self.data["idea"], {"cost_bps": 0}),
                               (self.data["identity"], {"peer_issuer": "변경"}),
                               (self.data, {"action": "oos"})):
            with patch.dict(section, value):
                self.write("train", self.data)
                self.assertFalse(self.read()["levels"])
        (self.folder / "train.json").unlink()
        self.assertTrue(self.read()["issues"])

    def test_forward_only_from_committed_rows(self):
        self.register()
        self.assertEqual(self.step("freeze"), "freeze")
        self.assertEqual(self.step("oos", 30, 6), "oos")
        self.assertEqual(self.read()["dates"][-1], lab_demo.close(30)[:10])
        self.assertEqual(self.step("forward", 36), "forward")
        self.assertEqual(self.step("forward", 40), "forward")
        with patch.object(development, "_source", side_effect=AssertionError("no input reads")):
            basket = self.read()
        self.assertIn("후속 관측", basket["stage"])
        self.assertIn("과거 자료 재현", basket["stage"])
        self.assertEqual(basket["dates"], [lab_demo.close(i)[:10] for i in range(36, 45)])
        self.assertEqual(basket["levels"][0], 100)
        self.assertEqual(self.step("forward", 46), "forward_failed")
        self.assertFalse(self.read()["levels"])
        self.assertEqual(self.step("forward", 44), "forward")
        self.assertEqual(len(self.read()["levels"]), 13)

    def test_no_bridging_dates_or_weekly_annualization(self):
        self.data["idea"]["periods_per_year"] = 52
        self.register()
        self.assertFalse(self.read()["levels"])
        rows = index_engine.backtest(self.data["idea"], self.rules[9], self.data["periods"])["rows"]
        with self.assertRaises(ValueError):
            timing_basket._levels(rows[:2] + rows[3:])
        with patch.dict(rows[0], available_at=lab_demo.close(2)), self.assertRaises(ValueError):
            timing_basket._levels(rows)

    def test_late_final_close_preserves_only_prior_observations(self):
        self.data["periods"][-1]["available_at"] = self.data["idea"]["as_of"] = lab_demo.close(31)
        self.register()
        result = self.read()
        self.assertEqual(result["dates"][-1], lab_demo.close(29)[:10])
        self.assertEqual(len(result["levels"]), 30)
        self.assertIn("공개", result["issues"][0])


if __name__ == "__main__":
    unittest.main()
