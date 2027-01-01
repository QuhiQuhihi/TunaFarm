"""Reproduce two public XBRL queries. Only preparation downloads files."""

import argparse
from contextlib import closing
import csv
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
IMAGE = "tuna-farm-xule:30057"
MIRROR = (
    "https://raw.githubusercontent.com/dgunning/edgartools/"
    "bda0aea1c9fa76334ffd08b490662339a6a7bb31/tests/fixtures/"
)
CONCEPT = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
SOURCES = {
    "build/xule.zip": (
        "https://codeload.github.com/xbrlus/xule/zip/refs/tags/30057",
        "106742cb2fc1af38a6fd7c4f664d77fad7bd816118f2e0a229824b6807d54f0d",
    ),
    "build/EDGAR.zip": (
        "https://codeload.github.com/Arelle/EDGAR/zip/refs/tags/26.1.3",
        "636f2250914203d946199ac9aa06bae933c0fbeff49adee5d2da53ec1c4edb6b",
    ),
    "aapl.zip": (
        MIRROR + "attachments/aapl/20250329/0000320193-25-000057-xbrl.zip",
        "5fb166d48bfcbe7467084a538ddd59ac849e1f33ae4a7ebebac10c89060cc4e9",
    ),
    "msft/msft-20240630.htm": (
        MIRROR + "xbrl/msft/10k_2024/msft-20240630.htm",
        "76d9bd1e2f42e82adc71d7639253c80e53e7674df86590d2234cd1fe7da610e9",
    ),
    "msft/msft-20240730.xsd": (
        MIRROR + "xbrl/msft/10k_2024/msft-20240730.xsd",
        "0b71b0995cba38320a588bdeed7a516be06e1f681832ccb7f6d274bdb965d554",
    ),
    "2024.zip": (
        "https://xbrl.sec.gov/2024.zip",
        "418477e806d5a2d6b21376a26c01fc373d549dae8d18f223a6ebddf80680bdf0",
    ),
    "2023.zip": (
        "https://xbrl.sec.gov/2023.zip",
        "0b5cd8689d9b2fdda525b15603b459171c624e175079d90a917ca1e518c592e4",
    ),
    "us-gaap-2024.zip": (
        "https://xbrl.fasb.org/us-gaap/2024/us-gaap-2024.zip",
        "decdd417d86ff7bfb5ca166c0ca1001017aea873673544a8d7f91c34bf5d82df",
    ),
    "us-gaap-2023.zip": (
        "https://xbrl.fasb.org/us-gaap/2023/us-gaap-2023.zip",
        "b48fbb7be5cbaef5532ebff51394176ca6e7241ffce5fc88812485b8e6f9d6fd",
    ),
    "srt-2024.zip": (
        "https://xbrl.fasb.org/srt/2024/srt-2024.zip",
        "136d16f1bf62ca1966300231b2b399f90631ba703381aeec467e9bec4f3867eb",
    ),
    "srt-2023.zip": (
        "https://xbrl.fasb.org/srt/2023/srt-2023.zip",
        "e1a667a56cde32af35fcf5a1936691bd4d22e52a29ce2af7218c5ef4c23810de",
    ),
}

# Controls from the official SEC statements of operations, in millions of USD.
FILINGS = {
    "aapl": {
        "cik": "0000320193", "accession": "0000320193-25-000057", "form": "10-Q",
        "filed": "2025-05-02", "end": "2025-03-29", "taxonomy": "2024",
        "controls": {
            "quarter": ("2024-12-29", None, 95_359),
            "products": ("2024-12-29", "us-gaap:ProductMember", 68_714),
            "services": ("2024-12-29", "us-gaap:ServiceMember", 26_645),
            "six_months": ("2024-09-29", None, 219_659),
        },
    },
    "msft": {
        "cik": "0000789019", "accession": "0000950170-24-087843", "form": "10-K",
        "filed": "2024-07-30", "end": "2024-06-30", "taxonomy": "2023",
        "controls": {"annual": ("2023-07-01", None, 245_122)},
    },
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(root, offline):
    for name, (url, expected) in SOURCES.items():
        path = root / name
        if not path.exists() and not offline:
            path.parent.mkdir(parents=True, exist_ok=True)
            req = Request(url, headers={"User-Agent": "Tuna Farm (XBRL taxonomy download)"})
            with urlopen(req, timeout=90) as response:
                raw = response.read(32 * 1024 * 1024)
            require(hashlib.sha256(raw).hexdigest() == expected, f"Download changed: {url}")
            path.write_bytes(raw)
        require(path.is_file() and digest(path) == expected, f"Check cached file: {name}")
    if not offline:
        with TemporaryDirectory(dir=root) as tmp:
            for filename in ("EDGAR.zip", "xule.zip"):
                shutil.copyfile(root / "build" / filename, Path(tmp) / filename)
            subprocess.run(["docker", "build", "-t", IMAGE, "-f", HERE / "Dockerfile", tmp], check=True)
    return subprocess.check_output(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"], text=True).strip()


def check_facts(folder, spec):
    logs = json.loads((folder / "log.json").read_text("utf-8"))["log"]
    errors = [row["code"] for row in logs if row["level"] != "info"]
    require(not errors, f"Arelle/XULE diagnostics: {errors[:5]}")
    require(any("validated in " in row["message"]["text"] for row in logs), "Validation missing")
    # Block-text footnotes exceed the CSV reader's 128 KiB default.
    previous = csv.field_size_limit(16 * 1024 * 1024)
    try:
        with (folder / "facts.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))[1:]
    finally:
        csv.field_size_limit(previous)
    for field, value in [("EntityCentralIndexKey", spec["cik"]), ("DocumentType", spec["form"]),
                         ("DocumentPeriodEndDate", spec["end"])]:
        require({r[4] for r in rows if r[0] == "dei:" + field} == {value}, f"Check {field}")
    matched = {}
    for label, (start, member, expected) in spec["controls"].items():
        queries = [row for row in logs if row["code"] == "tuna_" + label]
        require(len(queries) == 1, f"Expected one XULE result for {label}, got {len(queries)}")
        require(len(queries[0]["refs"]) == 1, f"Ambiguous source for {label}")
        ref = queries[0]["refs"][0]
        props = {item[0]: item[1:] for item in ref["properties"]}
        context, aspects = props["contextRef"]
        dims = ["srt:ProductOrServiceAxis", member] if member else []
        unit, measures = props["unitRef"]
        require(measures == [["measure", "iso4217:USD"]], f"Check {label} unit")
        require(props["QName"] == [CONCEPT] and props["decimals"] == ["-6"], label)
        require(props["namespace"] == ["http://fasb.org/us-gaap/" + spec["taxonomy"]], label)
        amount = int(props["value"][0])
        require(amount == expected * 1_000_000, f"Check SEC statement: {label}")
        require(["entity", spec["cik"], [["scheme", "http://www.sec.gov/CIK"]]] in aspects, label)
        # The same fact can be printed more than once. Never sum repeated disclosures.
        candidates = [r for r in rows if r[:2] == [CONCEPT, context]]
        expected_row = [CONCEPT, context, unit.split()[0], "-6", str(amount), start, spec["end"], *dims]
        require(candidates and all(r == expected_row for r in candidates), f"Context mismatch: {label}")
        matched[label] = {"value_usd": amount, "start": start, "end": spec["end"],
                          "dimensions": dict([dims]) if dims else {}, "context": context,
                          "href": ref["href"], "occurrences": len(candidates)}
    if "quarter" in matched:
        require(matched["quarter"]["value_usd"] == sum(
            matched[k]["value_usd"] for k in ("products", "services")), "Sales mismatch")
    return {"fact_rows": len(rows), "sales": matched}


def run_filing(root, target, symbol, spec, image):
    folder = target / symbol
    folder.mkdir()
    year = spec["taxonomy"]
    entry = symbol + "-" + spec["end"].replace("-", "") + ".htm"
    with TemporaryDirectory(dir=root) as staging:
        work = Path(staging)
        for package in ("us-gaap", "srt"):
            shutil.copyfile(root / f"{package}-{year}.zip", work / f"{package}.zip")
        with ZipFile(root / f"{year}.zip") as archive:
            archive.extractall(work / "cache/https")
        if symbol == "aapl":
            with ZipFile(root / "aapl.zip") as archive:
                archive.extractall(work)
        else:
            # The mirror adds a newline before the XML declaration and names the schema by filing date.
            raw = (root / "msft" / entry).read_bytes()
            require(raw.startswith(b"\n<?xml"), "Unexpected mirror header")
            (work / entry).write_bytes(raw[1:])
            shutil.copyfile(root / "msft/msft-20240730.xsd", work / "msft-20240630.xsd")
        rule = work / "sales.xule"
        shutil.copyfile(HERE / (symbol + ".xule"), rule)
        base = ["docker", "run", "--rm", "--network=none", "--pull=never",
                "-v", f"{work}:/work", image, "--internetConnectivity=offline",
                "--xule-rule-set=/work/rules.zip"]
        subprocess.run([*base, "--xule-compile=/work/sales.xule", "--xule-compile-type=json"], check=True)
        subprocess.run([*base, "--xule-run", "--cacheDirectory=/work/cache",
                        "--packages=/work/us-gaap.zip|/work/srt.zip", "-f", "/work/" + entry,
                        "--validate", "--facts=/work/facts.csv", "--logFile=/work/log.json",
                        "--factListCols=Name,contextRef,unitRef,Dec,Value,Period,Dimensions"], check=True)
        for name in ("log.json", "facts.csv", "sales.xule"):
            shutil.copyfile(work / name, folder / name)
        info = {k: v for k, v in spec.items() if k != "controls"}
        sec_path = f"{int(spec['cik'])}/{spec['accession'].replace('-', '')}/{entry}"
        return {**info, **check_facts(folder, spec), "rule_sha256": digest(rule),
                "input_sha256": digest(work / entry), "available_at": None,
                "sec": "https://www.sec.gov/Archives/edgar/data/" + sec_path}


def compare_msft(path, filing):
    sale = filing["sales"]["annual"]
    query = """
        SELECT value, source_version FROM fact
        WHERE source='SEC XBRL' AND issuer_id=? AND accession=? AND filed=?
          AND concept=? AND period_start=? AND period_end=?
          AND unit='USD' AND metric='revenue' AND period_kind='annual'
    """
    params = (filing["cik"], filing["accession"], filing["filed"],
              CONCEPT.split(":")[1], sale["start"], sale["end"])
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(query, params).fetchall()
    require(len(rows) == 1, f"Expected one Company Facts observation, got {len(rows)}")
    amount, version = rows[0]
    require(amount == sale["value_usd"], "Company Facts mismatch")
    return {"match": True, "source_version": version}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="Use only the cached sources and image.")
    parser.add_argument("--compare-msft", type=Path, metavar="CURRENT_SQLITE",
                        help="Also compare the same annual revenue with a local SEC XBRL feed.")
    args = parser.parse_args()
    root = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm/Filings/xule"
    target = root / "runs" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target.mkdir(parents=True)
    image = prepare(root, args.offline)
    checks = {name: run_filing(root, target, name, filing, image) for name, filing in FILINGS.items()}
    if args.compare_msft:
        checks["msft"]["company_facts"] = compare_msft(args.compare_msft, checks["msft"])
    result = {"status": "passed", "completed_at": datetime.now(UTC).isoformat(), "image_id": image,
              "concept": CONCEPT, "sources": SOURCES, "filings": checks}
    output = target / "check.json"
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
