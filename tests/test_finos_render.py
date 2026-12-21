"""Script-free FINOS widget rendering across both demo strategies."""

import json
import unittest
from pathlib import Path

from tuna_farm.analysis import analyze
from tuna_farm.finos_render import render_widget
from tuna_farm.widgets import WIDGET_IDS, tables, widgets


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = {}
        for name in ("active", "passive"):
            path = Path(__file__).resolve().parents[1] / "examples" / f"{name}.json"
            result = analyze(json.loads(path.read_text(encoding="utf-8")))
            cls.items[result["run_id"]] = {"result": result}
        cls.columns = {slug: widgets(cls.items)["tuna_farm_" + slug]["data"]["table"]["columnsDefs"]
                       for slug in WIDGET_IDS}

    def test_demo_projections(self):
        for item in self.items.values():
            ctx = item["result"]["context"]
            for slug in WIDGET_IDS:
                with self.subTest(slug=slug, strategy=ctx["strategy"]):
                    rows = tables(self.items, slug, ctx["fund_id"]) if slug != "journal" else []
                    html = render_widget(slug, rows, ctx, self.columns[slug], "light")
                    self.assertIn("tuna-farm-finos light", html)
                    self.assertIn(ctx["fund_id"], html)
                    self.assertIn("합성 예시", html)
                    self.assertNotIn("<script", html)
                    self.assertNotIn("https://", html)
                    if slug == "performance":
                        self.assertEqual(html.count("<polyline"), 2)
                        self.assertIn("<table>", html)
                    elif slug == "summary":
                        self.assertIn(item["result"]["run_id"], html)
                        self.assertIn("검토 대기", html)
                    elif slug == "journal":
                        self.assertIn("초안", html)
                    elif rows:
                        self.assertIn("<tbody>", html)

    def test_escaped_text_numeric_and_theme(self):
        unsafe = '"><script>alert(1)</script>'
        for slug, row in (("journal", {"owner": unsafe, "finding": unsafe, "trading_r1": unsafe}),
                          ("sectors", {"sector": unsafe, "benchmark_pct": unsafe, "fund_pct": 0})):
            html = render_widget(slug, [row], {"fund_id": unsafe}, self.columns[slug], unsafe)
            self.assertIn("tuna-farm-finos dark", html)
            self.assertNotIn("<script", html)
            self.assertGreaterEqual(html.count("&lt;script&gt;"), 2)
            self.assertIn("—", html)
            if slug == "sectors":
                self.assertIn("0.000", html)


if __name__ == "__main__":
    unittest.main()
