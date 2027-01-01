"""Offline research preparation. No current accounts, private workspace or outside sources."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import development_workspace as desk
from tuna_farm import (
    feed_archive,
    feed_quality,
    lab,
    product_ideas,
    study_batch,
    theme_feed_store,
    theme_feeds,
    theme_universe,
)
from tuna_farm import study_pipeline as pipeline
from tuna_farm.study_panel import compile_study
from tuna_farm.study_sample import sample


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan = sample()
        self.data, self.spec = self.plan["data"], self.plan["spec"]
        self.days = self.data["calendar"]
        self.start = self.spec["start_at"]
        self.universe = self.data["universes"][0]
        self.filing = self.data["quarters"][0]

    def build(self):
        return compile_study(self.home, self.data, self.spec)

    def quote(self, sid, i):
        return next(r for r in self.data["prices"] if r["security_id"] == sid and r["at"] == self.days[i])

    def test_first_interval_inputs_and_signed_returns(self):
        copy = deepcopy(self.plan)
        result = self.build()
        self.assertEqual(copy, self.plan)
        self.assertEqual(len(result["methods"]), 27)
        self.assertEqual(len(result["periods"]), 20)
        period = result["periods"][0]
        self.assertEqual(len(period["stocks"]), 12)
        self.assertEqual(result["provenance"]["periods"][0]["universe"]["excluded"], ["omitted"])
        stock = period["stocks"][1]
        self.assertEqual(stock["security_id"], "S01")
        self.assertEqual(stock["quality"], 0.02)
        self.assertEqual(stock["value"], 8000000 / 5000000000)
        self.assertEqual(stock["adv"], 2000000000)
        self.assertAlmostEqual(stock["momentum"], self.quote("S01", 4)["level"] / self.quote("S01", 0)["level"] - 1)
        for sid, value in [("S01", stock["return"]), ("parent", period["benchmark"]),
                           ("peer", period["peer"]), ("rf", period["rf"])]:
            self.assertAlmostEqual(value, self.quote(sid, 6)["level"] / self.quote(sid, 5)["level"] - 1)

    def test_close_only_and_later_restatement(self):
        revised = dict(self.filing, available_at=self.start, operating_income=-100000000, source_ref="replacement")
        self.data["quarters"].append(revised)
        self.assertEqual(self.build()["periods"][0]["stocks"][0]["quality"], -0.1)
        revised["available_at"] = (datetime.fromisoformat(self.start) + timedelta(microseconds=1)).isoformat()
        first, second = self.build()["periods"][:2]
        self.assertEqual(first["stocks"][0]["quality"], 0.01)
        self.assertEqual(second["stocks"][0]["quality"], -0.1)
        revised["available_at"] = self.start
        for q in self.data["prices"]:
            if q["at"] == self.start:
                q["observed_at"] = self.start.replace("15:30", "15:00")
        self.assertEqual(self.build()["periods"][0]["stocks"][0]["quality"], 0.01)

    def test_same_day_revisions_not_applied_to_prior_period(self):
        new = deepcopy(self.universe)
        new.update(available_at=self.days[6], source_ref="correction")
        new["members"][0]["sector"] = "수정 업종"
        self.data["universes"].append(new)
        first, second = self.build()["periods"][:2]
        self.assertNotEqual(first["stocks"][0]["sector"], "수정 업종")
        self.assertEqual(second["stocks"][0]["sector"], "수정 업종")
        new["members"].pop(0)
        with self.assertRaisesRegex(ValueError, "편출"):
            self.build()

    def test_no_silent_drop_or_backfill(self):
        for changes in ({"available_at": self.days[6]}, {"effective_at": self.days[6]}):
            with patch.dict(self.universe, changes), self.assertRaisesRegex(ValueError, "종목군"):
                self.build()
        with patch.dict(self.filing, {"available_at": self.days[6]}), self.assertRaisesRegex(ValueError, "분기 실적"):
            self.build()
        with patch.dict(self.filing, {"period_start": "2024-07-01"}), self.assertRaisesRegex(ValueError, "단일 분기"):
            self.build()
        self.data["quarters"].append(dict(self.filing))
        with self.assertRaisesRegex(ValueError, "중복"):
            self.build()

    def test_no_current_prices_in_signal_or_filling_missing_liquidity(self):
        self.quote("S00", 0)["traded_value"] = 0
        self.quote("S00", 5)["traded_value"] = 9000000000
        self.assertEqual(self.build()["periods"][0]["stocks"][0]["adv"], 800000000)
        self.quote("S00", 0).pop("traded_value")
        with self.assertRaises(ValueError):
            self.build()

    def test_unusable_comparisons_are_withheld(self):
        for changes in ({"basis": "price"}, {"currency": "USD"}, {"peer_id": "parent"},
                        {"peer_id": "ACE-excluded"}, {"data_kind": "live"}):
            with self.subTest(changes=changes), patch.dict(self.data, changes), self.assertRaises(ValueError):
                self.build()
        for changes in ({"adv_days": 6}, {"momentum_days": 5}, {"as_of": self.days[-2]},
                        {"cost_bps": -1}, {"participation": 0}):
            with self.subTest(changes=changes), patch.dict(self.spec, changes), self.assertRaises(ValueError):
                self.build()
        for changes in ({"available_at": self.days[6]}, {"level": 0}, {"currency": "USD"},
                        {"observed_at": self.days[4]}):
            with self.subTest(changes=changes), patch.dict(self.quote("peer", 5), changes), self.assertRaises(ValueError):
                self.build()
        self.assertFalse(any(self.home.iterdir()))

    def test_price_vintages_order_and_duplicate_time(self):
        base = self.quote("S00", 5)
        before = self.build()["periods"]
        self.data["prices"].append(dict(base, available_at=self.days[6], level=9000))
        result = self.build()
        self.assertEqual(result["periods"], before)
        self.assertEqual(result["provenance"]["late_prices"], 1)
        self.data["prices"].append(dict(base))
        with self.assertRaisesRegex(ValueError, "중복"):
            self.build()

    def test_explicit_save_version_pinning_and_failed_trial(self):
        preview = pipeline.prepare(self.home, self.plan)
        self.assertFalse(any(self.home.iterdir()))
        receipt = pipeline.prepare(self.home, self.plan, save=True)
        self.assertEqual(receipt["source"], preview["source"])
        self.assertEqual(receipt, pipeline.prepare(self.home, self.plan, save=True))
        original = study_batch.read_prepared(self.home, receipt["source"])
        stored = self.home / "research_inputs" / "datasets" / (receipt["dataset"] + ".json")
        self.assertEqual(json.loads(stored.read_bytes()), self.data)
        self.spec["cost_bps"] += 2
        changed = pipeline.prepare(self.home, self.plan, save=True)
        self.assertNotEqual(changed["source"], receipt["source"])
        self.assertEqual(study_batch.read_prepared(self.home, receipt["source"]), original)
        self.assertFalse((self.home / "development_lab.sqlite").exists())
        server = SimpleNamespace(team_home=self.home, idea_path=self.home / "ideas.sqlite", personal=False)
        draft = product_ideas.submit(server.idea_path, "owner", {
            "title": "가상 연구", "investor_value": "과도한 편중 완화", "reference": "경쟁 ETF",
            "rule": "수익성", "counterargument": "비용 영향", "next_check": "재검토", "save_record": True})
        form = {"idea_id": draft["idea_id"], "version": "1", "source": receipt["source"],
                "experiment_id": "ex-1", "save_record": True}
        response = desk.submit_study(server, "owner", form)
        self.assertEqual((response["scored"], response["failed"]), (26, 1))
        study = lab.research(self.home / "development_lab.sqlite", "synthetic")["ex-1"]
        self.assertEqual(study["metrics"]["attempted"], 27)
        self.assertEqual(study["metrics"]["failed"], 1)
        failed, = [r for r in study["methods"].values() if r["status"] == "failed"]
        self.assertNotIn("excess", failed)
        self.assertNotIn("summary", failed)
        self.assertNotIn("freeze", study)
        file = self.home / "study_inputs" / (receipt["source"] + ".json")
        file.write_bytes(file.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            desk.submit_study(server, "owner", form)

    def test_private_paths_and_changed_raw_data(self):
        (self.home / ".git").mkdir()
        with self.assertRaises(ValueError):
            pipeline.prepare(self.home, self.plan, save=True)
        self.assertFalse((self.home / "study_inputs").exists())

    def test_csv_and_cli_preview_do_not_write(self):
        expected = pipeline.prepare(self.home, self.plan)
        args = ["--workspace", str(self.home), "prepare", str(self.home / "plan.json")]
        for name in ("prices", "quarters"):
            rows = self.data.pop(name)
            path = self.home / (name + ".csv")
            with path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            args.extend(["--" + name, str(path)])
        (self.home / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(pipeline.main(args), 0)
        self.assertEqual(json.loads(output.getvalue()), expected)
        self.assertFalse((self.home / "study_inputs").exists())
        (self.home / "prices.csv").write_text("a,a\n1,2\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(pipeline.main(args + ["--save"]), 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "blocked")
        self.assertFalse((self.home / "research_inputs").exists())

    def test_published_feed_to_study_needs_explicit_publication(self):
        root = self.home / "feeds"
        t = self.days[0]
        universe = {"source_time": t, "source_date": t[:10], "source_version": "original",
                    "source_url": "https://example.org", "observations": {}, "us_prices": []}
        roster = [{"role": "candidate", "symbol": "A", "identifier": "S00", "listing_id": 1,
                   "country": "KR", "layer": "가상", "statement": {"name": "예시", "id": "IS00"}}]
        view = {"updated_at": t, "sources": {}, "cases": {"T01": {
            **universe, "notion": "local", "roster": roster, "kr": {}, "us": "ETF", "us_name": "reference"}}}
        meta = {"audit_id": "audit", "snapshot": "release", "first_seen": t, "cases": {"T01": universe}}
        facts = [{"filed": t[:10], "period_kind": "quarter", "start": "2025-01-01", "end": "2025-03-31",
                  "accepted_at": t, "accession": "a-1", "source_url": "https://example.org",
                  "metric": k, "value": self.filing[k], "unit": "KRW", "concept": k}
                 for k in ("revenue", "operating_income", "net_income")]
        version = theme_universe.archive(root / "views", view)
        theme_feed_store.publish(root, version, view, meta, [("A", "IS00", "DART", facts, t, "v1")], {}, [])
        theme_universe.save(root / "published.json", {"version": version})
        status = feed_quality.sync(self.home)
        self.assertEqual(status["archive"]["facts"], 3)
        self.assertIn("availability_missing", status["issues"])
        form = pipeline.template(self.home, version, "T01", "KR", save=True)
        draft = json.loads((self.home / "research_inputs" / "templates" / form["file"]).read_bytes())
        self.assertEqual(form["publication_evidence_needed"], 1)
        self.assertEqual(draft["data"]["universes"][0]["sectors"], {"S00": ""})
        self.assertEqual(draft["data"]["publications"][0]["available_at"], "")
        self.assertNotIn("IS00", json.dumps(form))
        self.assertFalse((self.home / "study_inputs").exists())
        csv_path = self.home / "publications.csv"
        csv_path.write_text("issuer_id,accession,source_version,available_at,source_ref\n"
                            f"IS00,a-1,v1,{t},official-publication-1\n", encoding="utf-8")
        args = SimpleNamespace(file=self.home / "research_inputs" / "templates" / form["file"],
                               prices=None, quarters=None, publications=csv_path)
        self.data["data_kind"] = "historical"
        del self.data["quarters"]
        self.universe.pop("members")
        self.universe.update(feed_version=version, market="KR", theme="T01", sectors={"S00": "산업재"})
        self.data["publications"] = draft["data"]["publications"]
        with self.assertRaisesRegex(ValueError, "공개"):
            self.build()
        evidence, = pipeline._plan(args)["data"]["publications"]
        self.data["publications"] = [evidence]
        self.assertEqual(self.build()["periods"][0]["stocks"][0]["quality"], 0.01)
        with patch.dict(evidence, {"available_at": t.replace("15:30", "15:29")}), self.assertRaisesRegex(ValueError, "접수"):
            self.build()
        with patch.dict(self.universe, {"available_at": t.replace("15:30", "15:29")}), self.assertRaisesRegex(ValueError, "소급"):
            self.build()
        with patch.dict(evidence, {"source_version": "wrong"}), self.assertRaisesRegex(ValueError, "공개"):
            self.build()
        with patch.object(feed_archive, "capture", side_effect=ValueError("private")):
            self.assertEqual(feed_quality.sync(self.home)["issues"], ["archive_failed"])
        with feed_archive.open_release(self.home, version) as release:
            self.assertIsNone(release.quarters("A", "IS00", "KRW")[0]["available_at"])

    def test_scheduled_refresh_calls_archiving_after_publication(self):
        sources = [theme_feeds.theme_universe, theme_feeds.theme_dart, theme_feeds.theme_financials,
                   theme_feeds.theme_kr_peers, theme_feeds.theme_us_peers]
        for source in sources:
            self.enterContext(patch.object(source, "refresh", return_value={"cases": {}, "funds": {},
                                                                         "errors": [], "counts": [1]}))
        def after(home):
            self.assertTrue(theme_universe.read(home / "feeds/run.json")["published"])
            return {"status": "review"}

        with (patch.object(theme_feeds.theme_cases, "_batch", return_value={"id": "mock"}),
              patch.object(theme_feeds, "build") as build, patch.object(feed_quality, "sync", side_effect=after) as sync):
            theme_feeds.update(self.home)
            sync.assert_called_once_with(self.home)
            build.side_effect = ValueError("검증 보류")
            with self.assertRaisesRegex(ValueError, "검증 보류"):
                theme_feeds.update(self.home)
            sync.assert_called_once()
            failed = theme_universe.read(self.home / "research_inputs/quality.json")
            self.assertEqual((failed["status"], failed["issues"]), ("blocked", ["refresh_failed"]))
