"""Quarterly 97143aa replay. Run from the repository root using calculations.md."""

import argparse
import io
import json
import tarfile
from collections import Counter
from hashlib import sha256
from itertools import combinations

if __package__:
    from . import reference as ref
    from .config import DATA, prepare_data
else:
    import reference as ref
    from config import DATA, prepare_data

LAYERS = ("upper", "fixed", "dynamic")
ARCHIVE = DATA / "dynamicTreeCut-0.1.1.tar.gz"
ARCHIVE_DIGEST = "8ad78e78867a17c9c5fb448e8481adf99db403d0a879a36d7d288fd4953e602b"
SOURCE_DIGEST = "a8255383de0ab2894fa6108f20673e4d69b81d825e6f027383bb222dbb3c3959"


def dynamic_cut(archive):
    """Verify the distribution before reading the two required source files.

    No extraction, setup script, import from the source directory or network
    access. The in-memory compatibility changes reproduce the original study.
    """
    raw = archive.read_bytes()
    if sha256(raw).hexdigest() != ARCHIVE_DIGEST:
        raise ValueError("The dynamicTreeCut archive differs from the pinned 0.1.1 distribution.")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as package:
        files = ["dynamicTreeCut-0.1.1/dynamicTreeCut/" + n for n in ("R_func.py", "dynamicTreeCut.py")]
        source = b"\n".join(package.extractfile(name).read() for name in files)
    if sha256(source).hexdigest() != SOURCE_DIGEST:
        raise ValueError("The dynamicTreeCut source differs from the reference study.")
    source = source.decode("utf-8")
    import numpy as np

    # Ordinal ranks and frequency tables use NumPy. The unneeded optional
    # dataframe and debug file paths from the distribution stay disabled.
    for old, new in [
        ("import pandas as pd", ""),
        ("import dynamicTreeCut.df_apply", ""),
        ("from dynamicTreeCut.R_func import *", ""),
        ("np.in1d(", "np.isin("),
        ("Sizes = table(NumLabs)", "Sizes = np.unique(NumLabs,return_counts=True)[1]"),
        ("Sizes.iloc[", "Sizes["),
        ("get_rows(useObjects, distM)[:,obj]", "distM[useObjects,obj]"),
        ("matrix[_array, :][:, _array]", "matrix[np.ix_(_array, _array)]"),
        ('if os.path.isfile(".dynamicTreeCutSpyFile"):', "if False:"),
    ]:
        source = source.replace(old, new)
    namespace = {}
    # The archive and both modules were checked before these fixed substitutions.
    exec(compile(source, "dynamicTreeCut/archived.py", "exec"), namespace)  # noqa: S102

    def ordinal(values, method="ordinal"):
        if method != "ordinal":
            raise ValueError("Unexpected rank method")
        return np.argsort(np.argsort(values, kind="stable")) + 1

    namespace["rankdata"] = ordinal
    return namespace["cutreeHybrid"]


def fit_one(panel, t, cut, securities, symbols, matrices, prior_t):
    import numpy as np
    from scipy.spatial.distance import squareform

    snap, z, tree, distances, obs, spy = ref.sample(panel, t, securities, symbols)
    day, keys = snap["d"], snap["keys"]
    D = squareform(distances)
    lo = tree[max(1, int(np.round(len(tree) * 0.05))) - 1, 2]
    height = lo + 0.99 * (tree[-1, 2] - lo)
    if height <= D.max():
        raise ValueError("Unexpected cut height.")
    dynamic = cut(
        tree,
        D,
        cutHeight=height,
        minClusterSize=10,
        deepSplit=4,
        pamStage=True,
        pamRespectsDendro=True,
        verbose=0,
    )["labels"]
    if not np.all(dynamic > 0) or np.min(np.bincount(dynamic)[1:]) < 10:
        raise ValueError("Unassigned stocks or undersized clusters in the hybrid partition.")
    labels = ref.fixed_layers(tree)
    labels["dynamic"] = dynamic

    # Arrays are in the exact row order of snap.keys.
    matrices[day] = z
    matrices["tree:" + day] = tree
    if prior_t is not None:
        span = t - prior_t
        if not 55 <= span <= 67:
            raise ValueError("Unexpected number of sessions in the forward quarter.")
        test = obs[:, -span:]
        use = test.std(1) > 1e-12
        evaluated = np.full(test.shape, np.nan)
        evaluated[use] = ref.residuals(test[use], spy[-span:])
        matrices["test:" + day] = evaluated
        snap["span"] = span
    for level, lab in labels.items():
        groups, means = ref.clusters(level, lab, z, keys)
        cross = means @ means.T
        np.fill_diagonal(cross, -np.inf)
        for i, g in enumerate(groups):
            rival = int(cross[i].argmax())
            g.update(
                rival=rival,
                priorCross=float(cross[i, rival]),
                input=[],
                output=[],
                track=None,
                match=None,
                prev=None,
                next=None,
                event=None,
                validation=None,
            )
        snap[level] = groups
    upper = {k: g["i"] for g in snap["upper"] for k in g["m"]}
    fixed = {k: g["i"] for g in snap["fixed"] for k in g["m"]}
    for level in ("fixed", "dynamic"):
        for g in snap[level]:
            g["uppers"] = Counter(upper[k] for k in g["m"]).most_common()
            if level == "fixed":
                if len(g["uppers"]) != 1:
                    raise ValueError("Fixed cuts must refine the same Ward tree.")
            else:
                g["fixed"] = Counter(fixed[k] for k in g["m"]).most_common()
    return snap


def unique(counter, target):
    return target in counter and all(k == target or v < counter[target] for k, v in counter.items())


def link_groups(A, B, same_day=False):
    """Use the same ID rule for both quarterly and same-date cross-method matches."""
    inside = {x: g["i"] for g in A for x in g["m"]}
    outside = {x: g["i"] for g in B for x in g["m"]}
    if len(inside) != sum(len(g["m"]) for g in A) or len(outside) != sum(len(g["m"]) for g in B):
        raise ValueError("An instrument belongs to multiple groups in one partition.")
    rows = [Counter(outside[x] for x in a["m"] if x in outside) for a in A]
    cols = [Counter(inside[x] for x in b["m"] if x in inside) for b in B]
    major = {
        (i, j)
        for i, row in enumerate(rows)
        for j, n in row.items()
        if n >= 5 and n * 4 >= max(len(A[i]["m"]), len(B[j]["m"])) and min(A[i]["r"], B[j]["r"]) >= 0.20
    }
    split = {i for i, n in Counter(i for i, j in major).items() if n >= 2}
    merge = {j for j, n in Counter(j for i, j in major).items() if n >= 2}
    for i, a in enumerate(A):
        if not same_day:
            a["output"] = [[j, n, (i, j) in major] for j, n in rows[i].most_common()]
    for j, b in enumerate(B):
        largest, common = cols[j].most_common(1)[0] if cols[j] else (-1, 0)
        i = largest
        m = len(b["m"])
        kept = (
            common >= 2
            and 5 * common >= 3 * max(m, len(A[i]["m"]))
            and unique(cols[j], i)
            and unique(rows[i], j)
            and i not in split
            and j not in merge
        )
        if same_day:
            if kept:
                A[i]["match"] = j
                b["match"] = i
            continue
        b["input"] = [[k, n, (k, j) in major] for k, n in cols[j].most_common()]
        divided = any((k, j) in major and k in split for k in cols[j])
        merged = j in merge
        dispersed = (
            m >= 5
            and b["r"] >= 0.2
            and sum(cols[j].values()) == m
            and len(cols[j]) >= 3
            and 5 * common <= 2 * m
        )
        b["event"] = (
            "both"
            if divided and merged
            else "split"
            if divided
            else "merge"
            if merged
            else "birth"
            if dispersed
            else None
        )
        if kept:
            if A[i]["next"] is not None:
                raise ValueError("Duplicate successor")
            b["prev"], A[i]["next"], b["track"] = i, j, A[i]["track"]


def validate(data, matrices):
    """Compute evidence for formation t with returns in (t, t+1] only.

    'twice' is an ID outcome available at t+2. The client must time-gate it
    separately from the t+1 tests. Missing observations remain explicit.
    """
    import numpy as np

    snaps = data["snap"]
    for t, now in enumerate(snaps[:-1]):
        upcoming = snaps[t + 1]
        zz = matrices["test:" + upcoming["d"]]
        lookup = {k: i for i, k in enumerate(upcoming["keys"]) if np.isfinite(zz[i]).all()}

        def vec(m, zz=zz, lookup=lookup):
            return zz[[lookup[x] for x in sorted(m) if x in lookup]]

        def cross(a, b):
            return float(a.mean(0) @ b.mean(0)) if len(a) and len(b) else None

        def sufficient(observed, total):
            return observed >= 1 and observed * 5 >= 4 * total

        for level in LAYERS:
            A = snaps[t - 1][level] if t else []
            B, C = now[level], upcoming[level]
            for j, g in enumerate(B):
                m = g["m"]
                rival = g["rival"]
                other = B[rival]["m"]
                v, w = vec(m), vec(other)
                inner, outer = ref.avg_corr(v), cross(v, w)
                coverage = sufficient(len(v), len(m)) and sufficient(len(w), len(other))
                eligible = coverage and inner is not None and outer is not None
                edge = inner > outer if eligible else None
                source = sorted(i for i, n, major in g["input"] if major)
                siblings, origins, sib_coverage, src_coverage = [], [], [], []
                if g["event"] in ("split", "both"):
                    sib = sorted(
                        {k for i in source for k, n, major in A[i]["output"] if k != j and major}
                    )
                    if not sib:
                        raise ValueError("Missing sibling links")
                    for k in sib:
                        s = vec(B[k]["m"])
                        sib_coverage.append([k, len(s), len(B[k]["m"])])
                        ok = sufficient(len(s), len(B[k]["m"])) and sufficient(len(v), len(m))
                        siblings.append([k, cross(v, s) if ok else None])
                if g["event"] in ("merge", "both"):
                    if len(source) < 2:
                        raise ValueError("Missing merger links")
                    origin = {}
                    for i in source:
                        part = set(m).intersection(A[i]["m"])
                        z = vec(part)
                        src_coverage.append([i, len(z), len(part)])
                        origin[i] = z if sufficient(len(z), len(part)) else None
                    for p, q in combinations(source, 2):
                        corr = (
                            cross(origin[p], origin[q])
                            if origin[p] is not None and origin[q] is not None
                            else None
                        )
                        origins.append([p, q, corr])
                direct_ok = (
                    eligible
                    and all(x is not None and inner > x for _, x in siblings)
                    and all(x is not None and x > max(0, outer) for _, _, x in origins)
                )
                successor = C[g["next"]] if g["next"] is not None else None
                kept = successor is not None
                passed = bool(g["event"] and kept and edge and direct_ok)
                shared = len(set(m).intersection(successor["m"])) if kept else None
                size = len(successor["m"]) if kept else None
                extra = passed and level == "dynamic" and g["match"] is None
                expansion = bool(
                    passed
                    and level == "dynamic"
                    and 5 * shared >= 4 * len(m)
                    and successor["match"] is not None
                )
                bilateral = bool(passed and 10 * shared >= 7 * max(len(m), size))
                twice = bool(kept and successor["next"] is not None) if t + 2 < len(snaps) else None
                outcome = None
                if twice is not None and kept:
                    branch = sum(major for _, _, major in successor["output"]) >= 2
                    best = successor["output"][0][0] if successor["output"] else None
                    merged = (
                        best is not None
                        and sum(major for _, _, major in snaps[t + 2][level][best]["input"]) >= 2
                    )
                    outcome = "maintained" if twice else "reorganized" if branch or merged else "lost"
                g["validation"] = {
                    "outcome": outcome,
                    "asof": upcoming["d"],
                    "inner": inner,
                    "cross": outer,
                    "observed": len(v),
                    "other": len(w),
                    "rival": rival,
                    "coverage": coverage,
                    "edge": edge,
                    "siblings": siblings,
                    "origins": origins,
                    "siblingCoverage": sib_coverage,
                    "sourceCoverage": src_coverage,
                    "kept": kept,
                    "shared": shared,
                    "nextSize": size,
                    "independent": passed,
                    "twice": twice,
                    "extra": extra,
                    "priority": bilateral or expansion,
                    "bilateral": bilateral,
                    "expansion": expansion,
                }
    return summarize(data)


def summarize(data):
    snaps = data["snap"]
    stats = data["stats"]
    for level in LAYERS:
        transitions = [g for s in snaps[:-1] for g in s[level]]
        all_groups = [g for s in snaps for g in s[level]]
        detected = [g for g in all_groups if g["event"]]
        valid = [g for g in detected if g["validation"] is not None]
        passed = [g for g in valid if g["validation"]["independent"]]
        stats[level] = {
            "counts": [len(s[level]) for s in snaps],
            "events": len(detected),
            "eventTypes": Counter(g["event"] for g in detected),
            "evaluable": len(valid),
            "transitions": len(transitions),
            "inherited": sum(g["next"] is not None for g in transitions),
            "independent": len(passed),
            "twoEligible": sum(g["validation"]["twice"] is not None for g in passed),
            "maintained": sum(g["validation"]["twice"] is True for g in passed),
        }
    extra, priority, shared, same_only = [], [], 0, 0
    for t, s in enumerate(snaps[:-1]):
        for g in s["dynamic"]:
            v = g["validation"]
            if not v["independent"]:
                continue
            if v["extra"]:
                extra.append((t, g["i"]))
                if v["priority"]:
                    priority.append((t, g["i"]))
            elif s["fixed"][g["match"]]["validation"]["independent"]:
                shared += 1
            else:
                same_only += 1
    stats.update(shared=shared, sameOnly=same_only)
    for key, cases in [("extra", extra), ("priority", priority)]:
        selected = [snaps[t]["dynamic"][j] for t, j in cases]
        stats[key] = {
            "cases": cases,
            "count": len(cases),
            "types": Counter(g["event"] for g in selected),
            "outcomes": Counter(g["validation"]["outcome"] or "pending" for g in selected),
            "twoEligible": sum(g["validation"]["twice"] is not None for g in selected),
            "maintained": sum(g["validation"]["twice"] is True for g in selected),
        }

    return stats


def check_replay(data):
    """Regression checks for this specific retrospective source and configuration."""
    stats, snaps = data["stats"], data["snap"]
    expected = {
        "upper": {"events": 90, "inherited": 306},
        "fixed": {"events": 199, "independent": 49, "maintained": 24, "inherited": 570},
        "dynamic": {"events": 304, "independent": 51, "maintained": 20, "inherited": 277},
        "extra": {
            "count": 21,
            "twoEligible": 19,
            "maintained": 10,
            "outcomes": {"maintained": 10, "reorganized": 7, "lost": 2, "pending": 2},
        },
        "priority": {"count": 18, "twoEligible": 16, "maintained": 10},
    }
    for key, values in expected.items():
        for name, value in values.items():
            if stats[key][name] != value:
                raise ValueError(f"Replay mismatch at {key}.{name}: {stats[key][name]} != {value}")
    if (stats["shared"], stats["sameOnly"]) != (10, 20):
        raise ValueError("Unexpected overlap across methods")
    june = snaps[5]["dynamic"][164]
    sept = snaps[6]["dynamic"][107]
    dec = snaps[7]["dynamic"][139]
    if not all(
        [
            june["track"] == sept["track"] == dec["track"],
            june["input"] == [[17, 9, True]],
            len(snaps[4]["dynamic"][17]["m"]) == 28,
            tuple(june["fixed"][0]) == (36, 10) and len(snaps[5]["fixed"][36]["m"]) == 26,
            len(set(june["m"]) & set(dec["m"])) == 8,
            (june["validation"]["shared"], sept["validation"]["shared"]) == (9, 10),
            sept["match"] == 114 and june["match"] is None,
            round(june["validation"]["inner"], 3) == 0.440,
            round(june["validation"]["cross"], 3) == 0.346,
        ]
    ):
        raise ValueError("Data-center power example does not reproduce")


def run():
    import numpy as np

    cut = dynamic_cut(ARCHIVE)
    panel = ref.read_panel()
    data = {"symbols": [], "snap": [], "stats": {}, "snapshot": ref.DIGEST, "ref": ref.REF}
    securities, matrices, counter, previous = {}, {}, 0, None
    for t in ref.period_ends(panel, quarterly=True):
        snap = fit_one(panel, t, cut, securities, data["symbols"], matrices, previous)
        previous = t
        if data["snap"]:
            for level in LAYERS:
                link_groups(data["snap"][-1][level], snap[level])
        link_groups(snap["fixed"], snap["dynamic"], same_day=True)
        for level in LAYERS:
            for g in snap[level]:
                if not g["track"]:
                    counter += 1
                    g["track"] = counter
        data["snap"].append(snap)
        print(snap["d"], len(snap["keys"]), [len(snap[level]) for level in LAYERS], flush=True)

    ref.read_panel()
    validate(data, matrices)
    check_replay(data)
    np.savez(DATA / "residuals.npz", **matrices)
    ref.write_json("quarterly.json", data)
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--recheck",
        action="store_true",
        help="Recompute and compare forward tests using only local generated data.",
    )
    args = parser.parse_args()
    ref.require_versions(2)
    import numpy as np

    prepare_data()
    if args.recheck:
        result = json.loads((DATA / "quarterly.json").read_text(encoding="utf-8"))
        if result["snapshot"] != ref.DIGEST or result["ref"] != ref.REF or len(result["snap"]) != 11:
            raise ValueError("Wrong reference or snapshot")
        original = json.dumps(result, sort_keys=True)
        with np.load(DATA / "residuals.npz", allow_pickle=False) as arrays:
            validate(result, arrays)
        check_replay(result)
        if json.dumps(result, sort_keys=True) != original:
            raise ValueError("Stored forward checks differ from recomputation")
    else:
        result = run()
    print(json.dumps(result["stats"], ensure_ascii=False))


if __name__ == "__main__":
    main()
