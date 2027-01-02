"""Frozen source imports and common 252-session calculations for the US Atlas."""

import json
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from functools import cache
from pathlib import Path

if __package__:
    from .config import DATA, ROOT
else:
    from config import DATA, ROOT

REF = "97143aaf81e9877aa166960a0715788972926e5f"
DIGEST = "8009bc3eafb0d070d24a34a224e109eeaa6261cfb89c64d42140498bf1037bab"


def require_versions(threads):
    """Run before numerical imports in the standalone tools."""
    os.environ["OPENBLAS_NUM_THREADS"] = str(threads)
    os.environ["OMP_NUM_THREADS"] = str(threads)
    import numpy as np
    import scipy

    if (np.__version__, scipy.__version__) != ("2.6.0", "1.18.1"):
        raise RuntimeError("This replay requires numpy==2.6.0 and scipy==1.18.1.")


@cache
def load_source():
    """Import read-only data and PC1 routines from the pinned Git objects."""
    if "tuna_farm" in sys.modules:
        raise RuntimeError(
            "Run the calculation in a fresh Python process to avoid mixing source versions."
        )
    with tempfile.TemporaryDirectory(prefix="atlas-source-") as folder:
        archive = Path(folder) / "source.zip"
        subprocess.run(
            [
                "git",
                "--no-replace-objects",
                "archive",
                "--format=zip",
                "-o",
                str(archive),
                REF,
                "src/tuna_farm",
            ],
            cwd=ROOT,
            check=True,
        )
        sys.path.insert(0, str(archive / "src"))
        try:
            from tuna_farm import theme_neighbors, timing_data, timing_stocks
        finally:
            sys.path.pop(0)
        for module in (timing_data, timing_stocks, theme_neighbors):
            if not Path(module.__file__).is_relative_to(archive):
                raise RuntimeError("The import did not come from the pinned archive.")
    return timing_data, timing_stocks, theme_neighbors


def read_panel():
    timing_data, _, _ = load_source()
    panel = timing_data.load_panel()
    if panel["snapshot"] != DIGEST or not panel["retrospective_only"] or panel["currency"] != "USD":
        raise ValueError(
            "The authorized retrospective USD snapshot for the 97143aa replay is required."
        )
    return panel


def period_ends(panel, *, quarterly):
    if panel["dates"][-1] < "2026-10-01":
        raise ValueError("September 2026 must be complete.")
    indices = {d[:7]: i for i, d in enumerate(panel["dates"])}
    ends = [
        indices[m]
        for m in sorted(indices)
        if "2024-03" <= m <= "2026-09" and (int(m[-2:]) % 3 == 0) == quarterly
    ]
    if len(ends) != (11 if quarterly else 20):
        raise ValueError("Missing market observations between March 2024 and September 2026.")
    return ends


def residuals(returns, spy):
    """Remove PC1, clip each residual series, center it and restore unit norm."""
    import numpy as np

    _, _, neighbors = load_source()
    _, r, _ = neighbors._basis(returns, spy)
    bound = 3 * r.std(axis=1, ddof=1, keepdims=True)
    z = np.clip(r, -bound, bound)
    z -= z.mean(axis=1, keepdims=True)
    norms = np.linalg.norm(z, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms < 1e-12):
        raise ValueError("Degenerate residual series.")
    return z / norms


def avg_corr(z):
    """Mean over distinct stock pairs. Rows are centered, unit-length residuals."""
    n = len(z)
    s = z.sum(axis=0)
    return float((s @ s - n) / (n * (n - 1))) if n >= 2 else None


def sample(panel, t, securities, symbols):
    import numpy as np
    from scipy.cluster.hierarchy import linkage
    from scipy.spatial.distance import squareform

    _, stocks_reader, _ = load_source()
    dates = tuple(panel["dates"][t - 252 : t + 1])
    if len(dates) != 253:
        raise ValueError("Not enough closes for 252 daily returns.")
    spot = np.asarray(panel["prices"]["SPY"][t - 252 : t + 1])
    spy = spot[1:] / spot[:-1] - 1
    path, stamp = stocks_reader._source(dates, None, panel["snapshot"])
    total, stocks, prices, _ = stocks_reader._quotes(path, stamp, dates)
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        x = prices[:, 1:] / prices[:, :-1] - 1
        ok = (
            (prices > 0).all(1)
            & np.isfinite(prices).all(1)
            & np.isfinite(x).all(1)
            & (x.std(1) > 1e-12)
        )
    keys, renamed = [], {}
    for s, yes in zip(stocks, ok, strict=True):
        if not yes:
            continue
        key = tuple(s[k] for k in ("listing_id", "period_id", "symbol", "mic", "isin", "cusip"))
        idx = securities.setdefault(key, len(securities))
        if idx == len(symbols):
            symbols.append([key[2], s["name"], key[0], key[1], *key[3:]])
        elif symbols[idx][1] != s["name"]:
            renamed[idx] = s["name"]
        keys.append(idx)
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate security keys.")
    obs = x[ok]
    z = residuals(obs, spy)
    distances = np.sqrt(np.clip((1 - squareform(z @ z.T, checks=False)) / 2, 0, 1))
    tree = linkage(distances, method="ward")
    snap = {"d": dates[-1], "start": dates[0], "total": total, "keys": keys, "nameChanges": renamed}
    return snap, z, tree, distances, obs, spy


def fixed_layers(tree):
    from scipy.cluster.hierarchy import fcluster

    return {
        layer: fcluster(tree, size, criterion="maxclust")
        for layer, size in (("upper", 80), ("fixed", 180))
    }


def clusters(layer, labels, z, keys):
    """Sort by cluster number, then centrality. Preserve the input order for ties."""
    import numpy as np

    rows = defaultdict(list)
    for i, label in enumerate(labels):
        rows[int(label)].append(i)
    if layer != "dynamic" and len(rows) != {"upper": 80, "fixed": 180}[layer]:
        raise ValueError("Unexpected fixed cut size.")
    groups, means = [], []
    for i, label in enumerate(sorted(rows)):
        row = rows[label]
        if len(row) < 2:
            raise ValueError("At least two stocks are required for pair correlation.")
        zg = z[row]
        order = np.argsort(-(zg @ zg.sum(axis=0)), kind="stable")
        members = [keys[row[j]] for j in order]
        groups.append({"i": i, "m": members, "r": avg_corr(zg)})
        means.append(zg.mean(axis=0))
    return groups, np.array(means)


def write_json(filename, data):
    """Only publish a fully serialized result."""
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    with tempfile.NamedTemporaryFile(dir=DATA, delete=False) as fp:
        temp = Path(fp.name)
    try:
        temp.write_text(encoded, encoding="utf-8")
        temp.replace(DATA / filename)
    finally:
        temp.unlink(missing_ok=True)
