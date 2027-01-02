"""Offline Explorer transport and point-in-time Atlas provenance."""

import gzip
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import explorer
from tuna_farm import explorer_atlas as atlas
from tuna_farm.explorer_workspace import ExplorerWorkspace


class AtlasExportTest(unittest.TestCase):
    def test_offline_shell_does_not_read_or_embed_local_observations(self):
        with patch.object(atlas, "load_atlas", side_effect=AssertionError):
            html = explorer.render({"funds": []})
        self.assertIn('id="atlasView"', html)
        for marker in ("ma-binary", "window.openai", "data-copy-basket", atlas._SNAPSHOT):
            self.assertNotIn(marker, html)


def _fixture():
    """Synthetic tickers, group memberships and dates, independent of local user data."""
    examples = {"2101": "power", "1035": "semi", "1734": "gold", "2700": "grid"}
    stocks = [[f"C{i}", f"종목 {i}"] for i in range(360)]
    days = []
    for month in range(3, 34):
        year, offset = divmod(month - 1, 12)
        stamp = f"{2024 + year}-{offset + 1:02d}-28"
        day = {"d": stamp, "b": "2023-03-28", "score": 0.5, "n": 360, "total": 500, "v": {}, "end": {}}
        for layer, size in (("a", 80), ("f", 180), ("x", 4 if month % 3 == 0 else 0)):
            groups = []
            for i in range(size):
                track = int(list(examples)[i]) if layer == "x" else (1 if layer == "a" else 81) + i
                lineage = track + 10 if layer != "a" else 0
                members = list(range(i, 360, size))
                groups.append([0 if month % 3 else track, 0 if month % 3 else lineage, "", members, 3200,
                               0, 100, "", None, (i + 1) % size, 250])
            day[layer] = groups
        days.append(day)
    # In June, C8 is no longer in the same cluster. An initial example cannot override this.
    june = days[3]["x"]
    june[0][3][2], june[1][3][2] = june[1][3][2], june[0][3][2]
    baskets = {key: {"formed": days[0]["d"], "seeds": [f"C{i + x}" for x in (8, 4, 0)],
                     "dates": {"private": "excluded"}} for i, key in enumerate(examples.values())}
    return {"ref": atlas._REF, "digest": atlas._SNAPSHOT, "dates": days, "s": stocks, "examples": examples,
            "baskets": baskets, "extra": "excluded"}


class AtlasTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, TUNA_ATLAS_DATA=root))
        self.path = Path(root) / "core.json.gz"
        desk = SimpleNamespace(personal=False, team_home=Path(root), discovery={"/apps.json": []})
        self.handle = ExplorerWorkspace(desk).handle

    def write(self, data):
        self.path.write_bytes(gzip.compress(json.dumps(data).encode(), compresslevel=1))

    def test_only_atlas_request_reads_public_dated_data(self):
        self.write(_fixture())
        for key in ("owner", "path", "source", "widget", "idea_id"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.handle({"op": "market_atlas", key: "unexpected"})
        result = self.handle({"op": "market_atlas"})
        self.assertEqual(set(result), {"atlas"})
        self.assertEqual(set(result["atlas"]), {"s", "dates", "ref", "digest", "examples", "baskets"})
        self.assertEqual(result["atlas"]["baskets"]["power"],
                         {"formed": "2024-03-28", "seeds": ["C8", "C4", "C0"]})
        self.assertNotIn("excluded", json.dumps(result))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_origin_is_observation_specific_with_no_future_or_departed_seeds(self):
        self.write(_fixture())
        march = atlas.origin("20240328-CL2101-V1", atlas._SNAPSHOT)
        self.assertEqual(march, {"snapshot_id": "20240328-CL2101-V1", "cluster_id": "CL-2101",
                                 "lineage_id": "TH-2111", "as_of": "2024-03-28", "title": "혼합 · C0·C4",
                                 "seeds": ["C8", "C4", "C0"]})
        june = atlas.origin("20240628-CL2101-V1", atlas._SNAPSHOT)
        self.assertEqual(june["seeds"], ["C0", "C4", "C9"])
        upper = atlas.origin("20240628-RG0001-V1", atlas._SNAPSHOT)
        self.assertEqual((upper["cluster_id"], upper["lineage_id"]), ("RG-0001", ""))
        april = atlas.origin("M-20240428-A002-V1", atlas._SNAPSHOT)
        self.assertEqual((april["cluster_id"], april["lineage_id"]), ("M-20240428-A002", ""))
        for sid in ("20240628-CL0081-V1", "20240628-CL2101-V2", "20240428-CL2101-V1", "CL-2101"):
            with self.subTest(sid=sid), self.assertRaises(ValueError):
                atlas.origin(sid, atlas._SNAPSHOT)
        with self.assertRaises(ValueError):
            atlas.origin(march["snapshot_id"], "other")
        self.path.unlink()
        with self.assertRaises(ValueError):
            atlas.origin(march["snapshot_id"], atlas._SNAPSHOT)

    def test_missing_invalid_or_oversized_input_never_reports_local_paths(self):
        for payload in (None, b"invalid", gzip.compress(b'{"s":1,"s":2}'), gzip.compress(b"x" * (atlas._MAX_BYTES + 1))):
            if payload:
                self.path.write_bytes(payload)
            with self.assertRaises(ValueError) as error:
                self.handle({"op": "market_atlas"})
            self.assertNotIn(str(self.path.parent), str(error.exception))

    def test_reject_wrong_source_invalid_members_and_hidden_fields(self):
        for key in ("ref", "digest", "members", "day", "seeds"):
            data = _fixture()
            if key in ("ref", "digest"):
                data[key] = "other"
            elif key == "day":
                data["dates"][0]["notes"] = "excluded"
            elif key == "members":
                data["dates"][0]["x"][0][3][0] = -1
            else:
                data["baskets"]["power"]["seeds"] = ["C0", "C4", "C9"]
            self.write(data)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.handle({"op": "market_atlas"})
