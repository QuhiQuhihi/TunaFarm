"""A dated market observation stays distinct from the analyst's editable SVD basket."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tuna_farm import (
    development_workspace,
    explorer_ideas,
    product_ideas,
    timing_basket,
    timing_discovery,
    workflow_research,
)
from tuna_farm.explorer_workspace import ExplorerWorkspace
from tuna_farm.workflow_workspace import WorkflowDesk


class AtlasBasketLinkTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.desk = WorkflowDesk(None, root / "pilot", root / "team", history=root / "history")
        self.handle = ExplorerWorkspace(self.desk).handle
        self.origin = {
            "snapshot_id": "20250630-CL2101-V1",
            "cluster_id": "CL-2101",
            "lineage_id": "TH-1248",
            "as_of": "2025-06-30",
            "title": "관측 당시 가칭",
            "seeds": ["AA", "BB", "CC"],
        }
        self.lookup = self.enterContext(patch("tuna_farm.explorer_atlas.origin", return_value=self.origin))
        self.snapshot = "a" * 64
        self.enterContext(
            patch(
                "tuna_farm.theme_markets.panel",
                return_value={"dates": ["2024-06-28", "2025-09-30"], "snapshot": self.snapshot},
            )
        )
        self.values = {
            "title": "분석가의 가설",
            "investor_value": "",
            "idea_id": "",
            "version": "",
            "source_ref": "",
            "as_of": "2025-06-30",
            "snapshot": self.snapshot,
            "window": 252,
            "seeds": ["AA", "BB", "DD"],
            "symbols": ["AA", "BB", "DD"],
            "weighting": "equal",
            "seed_pct": 60,
        }
        result = {
            "start": "2024-06-28",
            "market_corr": 0.5,
            "eligible": 50,
            "seed_pct": 60,
            "tracking_error": 0.0,
            "optimized_te": 0.0,
            "seeds": [{"symbol": s} for s in self.values["seeds"]],
            "members": [
                {"symbol": s, "name": "가상 기업 " + s, "isin": f"US000000000{i}", "listing_id": i, "mic": "XNAS"}
                for i, s in enumerate(self.values["symbols"], 1)
            ],
        }
        self.enterContext(patch.object(timing_discovery, "_analysis", return_value=result))

    def save(self, *, confirm=True, **changes):
        return self.handle({"op": "save_basket", "values": {**self.values, **changes}, "confirm": confirm})

    def test_explicit_save_freezes_original_observation_beside_edited_seeds(self):
        self.handle({"op": "theme_context"})
        with self.assertRaises(ValueError):
            self.save(confirm=False, atlas_snapshot_id=self.origin["snapshot_id"])
        self.lookup.assert_not_called()
        self.assertFalse(self.desk.idea_path.exists())
        saved = self.save(atlas_snapshot_id=self.origin["snapshot_id"])
        self.lookup.assert_called_once_with(self.origin["snapshot_id"], self.snapshot)
        selection = {"idea_id": saved["idea_id"], "version": "1"}
        selected = self.handle(dict(op="theme_context", **selection))["selected"]
        self.assertEqual(selected["atlas_origin"], self.origin)
        self.assertEqual(selected["seeds"], self.values["seeds"])
        self.assertEqual(selected["title"], self.values["title"])
        summary = explorer_ideas.project(self.desk, "strategy", selection)["selected"]["basket"]
        self.assertEqual(summary["atlas_origin"], self.origin)
        self.assertNotIn("snapshot", summary)
        self.assertEqual(product_ideas.read(self.desk.idea_path, {})["ideas"], [])
        self.assertFalse(self.save(atlas_snapshot_id=self.origin["snapshot_id"])["added"])

    def test_revision_uses_selected_version_even_without_atlas_files(self):
        key = self.save(atlas_snapshot_id=self.origin["snapshot_id"])["idea_id"]
        self.lookup.side_effect = AssertionError("Saved history must not depend on today's files")
        self.save(idea_id=key, version="1", as_of="2025-06-27")
        self.save(idea_id=key, version="1", as_of="2025-09-30")
        self.save(idea_id=key, version="1", snapshot="b" * 64)
        self.save(idea_id=key, version="2", as_of="2025-09-30")
        for version, linked in enumerate((True, False, True, False, False), 1):
            basket = timing_basket.read_basket(self.desk, key, str(version), "")["theme_basket"]
            self.assertEqual(basket.get("atlas_origin"), self.origin if linked else None)

    def test_no_forged_future_or_conflicting_attribution(self):
        for change in (
            {"atlas_origin": self.origin},
            {"atlas_snapshot_id": None},
            {"atlas_snapshot_id": ""},
            {"idea_id": "other", "version": "1"},
            {"source_ref": "demo-cyber", "idea_id": "other"},
            {"as_of": "2025-06-27"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(**{"atlas_snapshot_id": self.origin["snapshot_id"], **change})
        self.lookup.side_effect = ValueError("자료판 불일치")
        with self.assertRaisesRegex(ValueError, "자료판"):
            self.save(atlas_snapshot_id=self.origin["snapshot_id"])
        self.assertFalse(self.desk.idea_path.exists())

    def test_ordinary_svd_stays_unlinked_and_observation_cannot_be_injected(self):
        key = self.save()["idea_id"]
        basket = development_workspace._ideas(self.desk)[key][1]["basket"]
        self.assertNotIn("atlas_origin", basket)
        self.lookup.assert_not_called()
        with self.assertRaises(ValueError):
            workflow_research.save_basket(self.desk, "author", dict(basket, atlas_origin=self.origin), "가상 테마")
        for change in (
            {"seeds": ["AA", "AA", "BB"]},
            {"as_of": "2025-03-31"},
            {"extra": "invalid"},
            {"lineage_id": "unverified"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                workflow_research._basket_members(dict(basket, atlas_origin={**self.origin, **change}))

    def test_monthly_and_upper_layer_observations_have_no_economic_lineage(self):
        for day, cluster, sid in (
            ("2025-05-30", "M-20250530-F001", "M-20250530-F001-V1"),
            ("2025-06-30", "RG-0003", "20250630-RG0003-V1"),
        ):
            origin = dict(self.origin, as_of=day, cluster_id=cluster, snapshot_id=sid, lineage_id="")
            self.lookup.return_value = origin
            key = self.save(atlas_snapshot_id=sid)["idea_id"]
            basket = timing_basket.read_basket(self.desk, key, "1", "")["theme_basket"]
            self.assertEqual(basket["atlas_origin"], origin)
            with self.assertRaises(ValueError):
                workflow_research._basket_members(dict(basket, atlas_origin=dict(origin, lineage_id="TH-0001")))
