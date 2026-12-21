"""End-to-end ETF desk checks using one synthetic period and local files only."""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm.__main__ import main
from tuna_farm.analysis import analyze
from tuna_farm.journal import record, records
from tuna_farm.report import render, render_case
from tuna_farm.workspace import Desk, calculate

START = "2026-06-01T16:00:00Z"
MID = "2026-06-02T16:00:00Z"
END = "2026-06-03T16:00:00Z"
AS_OF = "2026-06-03T17:00:00Z"


def monitor(strategy="active"):
    def series(first, second):
        return [{"start_at": start, "end_at": end, "available_at": end, "return": value}
                for start, end, value in ((START, MID, first), (MID, END, second))]

    common = {"currency": "USD", "benchmark_id": "SYNTH-TR"}
    positions = [
        {"security_id": "A", "name": "Synthetic A", "sector": "Tech", "fund_weight": .6, "benchmark_weight": .5},
        {"security_id": "CASH", "name": "Cash", "sector": "Cash", "fund_weight": .4, "benchmark_weight": .5},
    ]
    holdings = []
    for row, proposed in zip(positions, [.65, .35], strict=True):
        item = dict(row, issuer_id=row["security_id"], is_cash=row["security_id"] == "CASH")
        if strategy == "active":
            item.update(target_weight=proposed, rationale="Synthetic scenario")
        holdings.append(item)
    return {
        "case_id": f"case-{strategy}", "run_id": f"run-{strategy}",
        "context": {**common, "strategy": strategy, "as_of": AS_OF, "data_kind": "synthetic",
                    "fund_id": "FUND", "fund_name": "Synthetic ETF", "mandate": "long-only",
                    "hedge_policy": "none", "owner": "pm", "reviewer": "risk", "input_ref": "bundle"},
        "portfolio": {**common, "source_ref": "positions", "observed_at": START,
                      "available_at": START, "rows": holdings},
        "etf": {"currency": "USD", "source_ref": "quotes", "max_age_hours": 2, "snapshots": [
            {"observed_at": at, "available_at": at, "nav_per_share": nav, "market_price": nav,
             "bid": nav - .01, "ask": nav + .01, "shares_outstanding": 1000, "daily_value": 3000}
            for at, nav in ((START, 100), (END, 101.2))]},
        "tracking": {**common, "basis": "USD total return", "frequency": "daily", "periods_per_year": 252,
                     "source_ref": "returns", "nav_returns": series(.012, 0), "index_returns": series(0, .01)},
        "attribution": {**common, "basis": "USD total return", "source_ref": "contributions",
                        "start_at": START, "end_at": END, "available_at": END,
                        "nav_return": .012, "benchmark_return": .01,
                        "rows": [dict(positions[0], total_return=.02), dict(positions[1], total_return=0)]},
    }


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.db = self.out / "journal.sqlite"

    def test_both_mandates_work_without_event_dates(self):
        for strategy in ("active", "passive"):
            with self.subTest(strategy=strategy):
                result = calculate(monitor(strategy), self.out, self.db)
                self.assertFalse(result["checks_failed"] or result["warnings"])
                self.assertEqual(result["context"]["phase"], "monitor")
                self.assertAlmostEqual(result["tracking"]["difference_bps"], 20)
                self.assertEqual(result["attribution"]["summary"]["explained_bps"], 20)
                self.assertEqual(result["attribution"]["summary"]["residual_bps"], 0)
                self.assertEqual(len(result["tracking"]["series"]), 3)
                folder = self.out / result["run_id"]
                self.assertEqual(json.loads((folder / "result.json").read_text(encoding="utf-8")), result)
                report = (folder / "review.md").read_text(encoding="utf-8")
                self.assertEqual(report, render(result))
                history = records(self.db, case_id=result["case_id"])
                case = render_case(history, [], {result["run_id"]: result})
                for text in (case, report):
                    self.assertIn("Synthetic ETF", text)
                    self.assertNotIn("효력", text)
                    self.assertIn("모니터링", text)
                    if strategy == "active":
                        self.assertIn("초과수익률", text)
                        self.assertIn("액티브 위험", text)
                        self.assertNotIn("추적오차", text)
                    else:
                        self.assertIn("추적 차이", text)
                        self.assertIn("추적오차", text)
                        self.assertNotIn("리밸런싱", text)
                if strategy == "active":
                    self.assertLess(report.index("## 리밸런싱"), report.index("매니저 목표 비중"))
                    self.assertAlmostEqual(result["portfolio"]["summary"]["target_turnover"], .05)

    def test_misaligned_sections_do_not_erase_independent_results(self):
        for section, patch_data in (
            ("portfolio", {"currency": "EUR"}), ("portfolio", {"benchmark_id": "SYNTH-PRICE"}),
            ("etf", {"currency": "EUR"}), ("tracking", {"benchmark_id": "SYNTH-PRICE"}),
            ("attribution", {"currency": "EUR"}), ("attribution", {"benchmark_id": "SYNTH-PRICE"}),
            ("attribution", {"start_at": MID}), ("attribution", {"basis": "USD price"}),
            ("attribution", {"nav_return": .0123}), ("attribution", {"benchmark_return": .009}),
            ("attribution", {"available_at": "2026-06-03T17:00:01Z"}),
        ):
            with self.subTest(section=section, changes=patch_data):
                data = monitor()
                data[section].update(patch_data)
                result = analyze(data)
                self.assertEqual(set(result["checks_failed"]), {section})
                self.assertNotIn(section, result)
                self.assertTrue({"portfolio", "etf", "tracking", "attribution"} - {section} <= result.keys())
                self.assertIn("판단 보류", render(result))

    def test_legacy_event_defaults_to_passive_only_for_old_inputs(self):
        data = monitor("passive")
        context = data["context"]
        del context["strategy"]
        with self.assertRaises(ValueError):
            analyze(data)
        context.update(phase="post", announcement_at=START, effective_at=MID)
        with self.assertRaises(ValueError):
            analyze(data)
        for key in ("portfolio", "etf", "attribution"):
            del data[key]
        result = calculate(data, self.out, self.db)
        self.assertEqual(result["context"]["strategy"], "passive")
        self.assertIn("추적오차", render(result))
        self.assertNotIn("strategy", context)

    def test_desk_preserves_case_identity(self):
        desk = Desk(self.out, self.db)
        desk.add(monitor())
        mixed = monitor("passive")
        mixed["case_id"] = "case-active"
        with self.assertRaises(ValueError):
            desk.add(mixed)
        self.assertFalse((self.out / mixed["run_id"]).exists())
        event = monitor() | {"run_id": "event"}
        event["context"].update(phase="post", announcement_at=START, effective_at=MID)
        with self.assertRaises(ValueError):
            desk.add(event)
        self.assertEqual(list(desk.items), ["run-active"])
        self.assertEqual([row["id"] for row in records(self.db)], ["run-active"])

    def test_note_and_review_reload_only_with_the_selected_run(self):
        desk = Desk(self.out, self.db)
        item = desk.add(monitor())
        self.assertEqual(set(item["refs"]), {"bundle", "positions", "quotes", "returns", "contributions"})
        note = {"id": "memo", "kind": "note", "owner": "pm", "origin": "human", "run_id": "run-active",
                "finding": "Overweight", "hypothesis": "Intentional", "counterargument": "Timing",
                "next_check": "Verify decision log", "source_refs": ["positions", "contributions"]}
        for invalid in ({"run_id": "unknown"}, {"origin": "openbb"}, {"source_refs": ["unknown"]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                desk.add_note(note | invalid)
        notes = desk.add_note(note)
        self.assertEqual(len(notes), 1)
        self.assertEqual(desk.add_note(note), notes)
        record(self.db, {"id": "check", "kind": "review", "target_id": "memo", "owner": "risk",
                         "outcome": "unresolved", "comment": "Verify evidence"})
        reopened = Desk(self.out, self.db)
        other = reopened.add(monitor() | {"run_id": "other"})
        self.assertFalse(other["notes"] or other["reviews"])
        with self.assertRaises(ValueError):
            reopened.add_note(note)
        selected = reopened.add(monitor())
        self.assertEqual(selected["notes"], notes)
        self.assertEqual([row["id"] for row in selected["reviews"]], ["check"])

    def test_cli_export_inlines_escaped_selected_runs_without_starting_a_server(self):
        paths = []
        for strategy in ("active", "passive"):
            data = monitor(strategy)
            data["context"]["fund_name"] = f"Test </script> {strategy}"
            path = self.out / f"{strategy}.json"
            path.write_text(json.dumps(data), encoding="utf-8-sig")
            paths.append(str(path))
        html = self.out / "desk.html"
        args = ["app", *paths, "--out", str(self.out), "--db", str(self.db), "--export", str(html)]
        with redirect_stdout(StringIO()), patch("tuna_farm.workspace.local_server") as server:
            self.assertEqual(main(args), 0)
            server.assert_not_called()
        page = html.read_text(encoding="utf-8")
        self.assertIn("<title>Tuna Farm · ETF 운용</title>", page)
        self.assertNotIn("Test </script>", page)
        embedded = page.split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0]
        state = json.loads(embedded)
        self.assertIsNone(state["token"])
        self.assertEqual([item["result"]["context"]["fund_name"] for item in state["items"]],
                         ["Test </script> active", "Test </script> passive"])
        for token in ("/*JS*/", "/*CSS*/", "/*DATA*/"):
            self.assertNotIn(token, page)
