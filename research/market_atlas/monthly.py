"""Monthly observations between the eleven quarter ends. No new tracking IDs."""

if __package__:
    from . import reference as ref
    from .config import DATA, prepare_data
else:
    import reference as ref
    from config import DATA, prepare_data


def main():
    ref.require_versions(2)
    import numpy as np

    prepare_data()
    panel = ref.read_panel()
    symbols, securities, months, matrices = [], {}, [], {}
    for t in ref.period_ends(panel, quarterly=False):
        snap, z, tree, _, _, _ = ref.sample(panel, t, securities, symbols)
        snap["dynamic"] = []
        matrices[snap["d"]] = z.astype("float32")
        for level, labels in ref.fixed_layers(tree).items():
            snap[level], _ = ref.clusters(level, labels, z, snap["keys"])
        print(snap["d"], len(snap["keys"]), flush=True)
        months.append(snap)
    ref.read_panel()  # Recheck the source fingerprint before writing.
    np.savez(DATA / "mres.npz", **matrices)
    ref.write_json(
        "monthly.json", {"symbols": symbols, "snap": months, "snapshot": ref.DIGEST, "ref": ref.REF}
    )


if __name__ == "__main__":
    main()
