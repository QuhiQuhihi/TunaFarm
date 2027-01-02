"""Map equal-weight residual profiles into 2-D. Align each month to its predecessor."""

import json

if __package__:
    from . import reference
    from .config import DATA, prepare_data
else:
    import reference
    from config import DATA, prepare_data


def key(row):
    """Display names are mutable. Preserve every other identity field."""
    symbol, _, listing, period, mic, isin, cusip = row
    return symbol, listing, period, mic, isin, cusip


def load():
    """Reindex the 20 monthly slices locally without changing the quarterly IDs."""
    q = json.loads((DATA / "quarterly.json").read_text(encoding="utf-8"))
    monthly = json.loads((DATA / "monthly.json").read_text(encoding="utf-8"))
    for source, count in ((q, 11), (monthly, 20)):
        if (
            source["ref"] != reference.REF
            or source["snapshot"] != reference.DIGEST
            or len(source["snap"]) != count
        ):
            raise ValueError("One of the Atlas input files belongs to a different study.")
        if len({key(a) for a in source["symbols"]}) != len(source["symbols"]):
            raise ValueError("Duplicate security identifiers.")
    table = {key(k): i for i, k in enumerate(q["symbols"])}
    new = []
    for item in monthly["symbols"]:
        uid = key(item)
        if uid not in table:
            table[uid] = len(q["symbols"])
            q["symbols"].append(item)
        new.append(table[uid])
    for d in monthly["snap"]:
        d["keys"] = [new[i] for i in d["keys"]]
        d["nameChanges"] = {str(new[int(i)]): name for i, name in d["nameChanges"].items()}
        for g in d["upper"] + d["fixed"]:
            g["m"] = [new[i] for i in g["m"]]
    dates = sorted(q["snap"] + monthly["snap"], key=lambda item: item["d"])
    if len({item["d"][:7] for item in dates}) != 31:
        raise ValueError("Overlapping or missing month ends.")
    return q, dates


def solve(z, init=None):
    """Weighted stress majorization. Prioritize short distances without dropping distant pairs."""
    import numpy as np
    from scipy.spatial.distance import cdist

    S = np.clip(z @ z.T, -1, 1)
    D = np.sqrt((1 - S) * 0.5)
    W = np.exp(-10 * D * D) + 0.0005
    np.fill_diagonal(W, 0)
    if init is None:
        val, vec = np.linalg.eigh(S)
        p = vec[:, -2:] * np.sqrt(val[-2:])
        for c in range(2):
            if p[np.argmax(abs(p[:, c])), c] < 0:
                p[:, c] *= -1
    else:
        p = init.copy()
    # Weighted majorization, all pairs. Near neighbours carry greater weight.
    total = W.sum(1)[:, None]
    prod = W * D
    for _ in range(62):
        B = prod / np.maximum(cdist(p, p), 1e-7)
        candidate = ((W - B) @ p + B.sum(1)[:, None] * p) / total
        p = 0.27 * p + 0.73 * candidate
        p -= p.mean(0)
    return p, D


def project(d, zz, previous):
    import numpy as np
    from scipy.linalg import orthogonal_procrustes
    from scipy.spatial.distance import cdist
    from scipy.stats import spearmanr

    lookup = {k: i for i, k in enumerate(d["keys"])}
    groups = d["upper"] + d["fixed"] + d["dynamic"]
    distinct = {}
    sets = []
    ref = []
    for g in groups:
        k = tuple(sorted(g["m"]))
        if k not in distinct:
            distinct[k] = len(sets)
            sets.append(k)
        ref.append(distinct[k])
    means = np.array([zz[[lookup[i] for i in row]].mean(0) for row in sets])
    norms = np.linalg.norm(means, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms < 1e-12):
        raise ValueError("A group has no usable residual profile.")
    unit = means / norms
    init = None
    if previous:
        orig = [[previous[k] for k in row if k in previous] for row in sets]
        init = np.array([np.mean(ls, axis=0) if ls else np.zeros(2) for ls in orig])
        init += np.random.default_rng(983).normal(0, 0.008, size=init.shape)
        ev, ec = np.linalg.eigh(unit @ unit.T)
        fresh = ec[:, -2:] * np.sqrt(ev[-2:])
        fresh = fresh @ orthogonal_procrustes(fresh, init)[0]
        init = 0.48 * init + 0.52 * fresh
    p, D = solve(unit, init)
    start = len(d["upper"])
    nfixed = len(d["fixed"])
    t = ref[start : start + nfixed]
    if previous:
        keep = [i for i in t if orig[i]]
        if len(keep) < 2:
            raise ValueError("No common reference points for alignment.")
        tgt = init[keep] - init[keep].mean(0)
        p = p @ orthogonal_procrustes(p[keep] - p[keep].mean(0), tgt)[0]
    p = p / np.max(np.abs(p))
    xy = p[ref]
    upper = np.triu_indices(nfixed, 1)
    score = spearmanr(D[np.ix_(t, t)][upper], cdist(p[t], p[t])[upper]).statistic
    # Nearest neighbours with exact, unprojected distance for inspection.
    coords = []
    offset = 0
    for name in ["upper", "fixed", "dynamic"]:
        n = len(d[name])
        ids = ref[offset : offset + n]
        delta = D[np.ix_(ids, ids)]
        for i in range(n):
            nearest = np.argsort(delta[i])
            j = nearest[nearest != i][:3]
            coords.append(
                [
                    *np.rint(1000 * xy[offset + i]).astype(int).tolist(),
                    *[[int(b), round(float(delta[i, b]), 3)] for b in j],
                ]
            )
        offset += n
    anchor = {i: xy[start + g["i"]] for g in d["fixed"] for i in g["m"]}
    return [round(float(score), 3), coords], anchor


def main():
    reference.require_versions(1)
    import numpy as np

    prepare_data()
    _, dates = load()
    data = {}
    previous = None
    with (
        np.load(DATA / "residuals.npz", allow_pickle=False) as qm,
        np.load(DATA / "mres.npz", allow_pickle=False) as mm,
        np.errstate(invalid="raise", divide="raise"),
    ):
        for d in dates:
            date = d["d"]
            z = (qm if d["dynamic"] else mm)[date].astype("float64")
            if z.shape != (len(d["keys"]), 252):
                raise ValueError(f"Invalid residual matrix shape on {date}")
            data[date], previous = project(d, z, previous)
            print(date, len(data[date][1]), data[date][0])
    reference.write_json("geometry.json", data)


if __name__ == "__main__":
    main()
