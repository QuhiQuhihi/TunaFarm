"""Read a closed stock_etf_history release without attaching it to the desk journal."""
import hashlib
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .analysis import instant

COVERED = {
    "split": ("reported", "none_reported", "no_effective_split"),
    "dividend": ("reported", "none_reported", "no_eligible_events"),
}

# Required table contracts. The first field specifies the ordered primary key.
_TABLES = {
    "metadata": ("key", "value"),
    "validation": ("test", "observed expected result"),
    "flag_definitions": ("bit", "meaning"),
    "trading_calendar": ("country trade_date", ""),
    "sources": ("source_id", "name"),
    "listings": (
        "listing_id",
        ("identifier symbol mic country currency asset_type identity "
         "range_start range_end first_date last_date row_count is_active_listing"),
    ),
    "prices": ("listing_id trade_date", "open high low close volume adjusted_close adjustment_factor flags source_id"),
}
for _kind in ("stock", "etf"):
    _TABLES.update({
        f"{_kind}_master": ("listing_id", "identifier country currency price_count split_status dividend_status"
                             + (" profile_as_of index_as_of fee_as_of" if _kind == "etf" else "")),
        f"{_kind}_splits": ("split_id", "listing_id identifier ex_date numerator denominator split_ratio"),
        f"{_kind}_dividends": ("dividend_id", "listing_id identifier ex_date currency amount_per_share"),
        f"{_kind}_event_coverage": ("listing_id event_family", "start_date end_date result"),
        f"{_kind}_distribution_days": ("listing_id ex_date currency",
                                       "identifier components cash_per_share conflicting_amounts"),
    })


def _schema(db):
    tables = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE type='table'"))
    for name, (key, fields) in _TABLES.items():
        if name not in tables or tables[name].upper().startswith("CREATE VIRTUAL"):
            raise ValueError(f"missing required history table {name}")
        columns = list(db.execute(f"PRAGMA table_info({name})"))
        pk = [r["name"] for r in sorted(columns, key=lambda r: r["pk"]) if r["pk"]]
        if pk != key.split():
            raise ValueError(f"{name} requires unique primary key ({key})")
        missing = set(fields.split()).difference(row["name"] for row in columns)
        if missing:
            raise ValueError(f"{name} missing fields: {', '.join(sorted(missing))}")
    if {row[0] for row in db.execute("SELECT bit FROM flag_definitions")} != {1 << i for i in range(8)}:
        raise ValueError("unrecognized history flags")
    ddl = "\n".join(tables[name] for name in sorted(_TABLES))
    return hashlib.sha256(ddl.encode()).hexdigest()


def exchange_date(text):
    if not isinstance(text, str) or date.fromisoformat(text).isoformat() != text:
        raise ValueError("expected exchange date YYYY-MM-DD")
    return text


def _metadata(db):
    meta = dict(db.execute("SELECT key, value FROM metadata"))
    fields = {"start", "end", "updated_utc", "kr_through", "us_through", "daily_price_count",
              "kr_final_session_quotes", "us_final_session_quotes", "etf_listings", "stock_listings",
              "etf_price_count", "stock_price_count", "etf_splits", "stock_splits",
              "etf_distributions", "stock_dividend_components"}
    if meta.get("state") != "assembled" or not fields <= meta.keys():
        raise ValueError("incomplete history release metadata")
    start, end = exchange_date(meta["start"]), exchange_date(meta["end"])
    for key in ("kr_through", "us_through"):
        if not start <= exchange_date(meta[key]) <= end:
            raise ValueError(f"invalid {key} in history metadata")
    updated = instant(meta["updated_utc"])
    if updated > datetime.now(UTC):
        raise ValueError("history release timestamp is in the future")
    # A conservative calendar bound, not an assertion of an exchange closing time.
    if (updated.astimezone(timezone(timedelta(hours=9))).date().isoformat() < meta["kr_through"]
            or updated.astimezone(UTC).date().isoformat() < meta["us_through"]):
        raise ValueError("release timestamp precedes a reported session")
    return meta


def source_path(path):
    path = Path(path).expanduser().resolve(strict=True)
    if path.is_dir():
        files = list(path.glob("*.sqlite"))
        if len(files) != 1:
            raise ValueError("select a single history .sqlite file explicitly")
        path = files[0].resolve(strict=True)
    if not path.is_file():
        raise ValueError("expected a local history SQLite file")
    return path


def _fingerprint(path):
    # An immutable connection must never be used to ignore a writer or an
    # uncheckpointed release. Accept only standalone, closed snapshots.
    for suffix in ("-wal", "-shm", "-journal"):
        if path.with_name(path.name + suffix).exists():
            raise ValueError("use a closed, standalone history release without SQLite sidecars")
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


@contextmanager
def snapshot(path, expected_digest=None):
    """Hold a read-only connection until the result has been verified for publication."""
    path = source_path(path)
    before = _fingerprint(path)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("history snapshot changed, run a fresh audit")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA cache_size=-65536")
        db.execute("PRAGMA mmap_size=3221225472")
        schema = _schema(db)
        meta = _metadata(db)
        manifest = {
            "source_file": str(path), "sha256": digest, "schema_sha256": schema, "bytes": before[2],
            "snapshot_id": f"{meta['end']}-{digest[:16]}",
            "start": meta["start"], "end": meta["end"], "updated_utc": meta["updated_utc"],
            "through": {c: meta[c.lower() + "_through"] for c in ("KR", "US")},
            "retrieved_at": datetime.now(UTC).isoformat(),
            "prior_source_file": meta.get("refresh_base"),
            "sources": {str(k): v for k, v in db.execute("SELECT source_id, name FROM sources")},
            "flags": {str(k): v for k, v in db.execute("SELECT bit, meaning FROM flag_definitions")},
        }
        yield db, meta, manifest
    if _fingerprint(path) != before:
        raise ValueError("history snapshot changed during read, result discarded")


def _validation_matches(observed, expected):
    # The release stores counts, dates, identifiers and prices as text.
    if observed is None or expected is None:
        return False
    if observed == expected:
        return bool(str(observed).strip())
    try:
        left, right = Decimal(observed), Decimal(expected)
        return left.is_finite() and right.is_finite() and left == right
    except (InvalidOperation, TypeError):
        return False


def release_checks(db, meta, report):
    """Reconcile provider status, instrument mappings, splits and distribution totals."""
    failed, warnings = report["failures"], report["warnings"]
    release = meta["end"] + " |"
    tests = list(db.execute("SELECT test, result, observed, expected FROM validation"))
    if any(not isinstance(r[0], str) or not r[0].strip() for r in tests):
        failed.append("invalid validation record name")
    current = [r for r in tests if isinstance(r[0], str) and r[0].startswith(release)]
    problems = [r[0] for r in current if r[1] != "pass" or not _validation_matches(r[2], r[3])]
    report["source_validation"] = {
        "passed": len(current) - len(problems), "current": len(current),
        "other_releases": len(tests) - len(current), "failed_tests": problems,
    }
    if not current or problems:
        failed.append("missing or failed validation records for this release")
    if db.execute("SELECT 1 FROM sources WHERE name IS NULL OR trim(name)='' LIMIT 1").fetchone():
        failed.append("missing price source name")
    if db.execute("""SELECT 1 FROM listings WHERE listing_id<=0 OR trim(symbol)='' OR trim(mic)=''
                     OR symbol IS NULL OR mic IS NULL OR identifier IS NOT symbol||'.'||mic
                     OR identity IS NULL OR trim(identity)='' LIMIT 1""").fetchone():
        failed.append("invalid listing identifier or missing identity")
    report["overlapping_identifiers"] = db.execute("""
        SELECT count(DISTINCT a.identifier) FROM listings a JOIN listings b USING(identifier)
        WHERE a.listing_id < b.listing_id AND a.range_start <= b.range_end AND b.range_start <= a.range_end
    """).fetchone()[0]
    if report["overlapping_identifiers"]:
        warnings.append(f"overlapping identifier periods: {report['overlapping_identifiers']}")
    report["actions"] = {}
    for kind, asset in (("etf", "ETF"), ("stock", "Stock")):
        # Use only constants for table names. The master must cover exactly
        # the corresponding listing periods, including periods without prices.
        inconsistent = db.execute(f"""
            SELECT count(*) FROM listings l LEFT JOIN {kind}_master m USING(listing_id)
            WHERE (l.asset_type = ? OR m.listing_id IS NOT NULL) AND (
                l.asset_type IS NOT ? OR m.listing_id IS NULL OR m.identifier IS NOT l.identifier
                OR m.country IS NOT l.country OR m.currency IS NOT l.currency OR m.price_count IS NOT l.row_count)
        """, (asset, asset)).fetchone()[0]
        inconsistent += db.execute(f"""
            SELECT count(*) FROM {kind}_master m LEFT JOIN listings l USING(listing_id)
            WHERE l.listing_id IS NULL
        """).fetchone()[0]
        if inconsistent:
            failed.append(f"{kind} master mismatches: {inconsistent}")
        for family in ("split", "dividend"):
            events = f"{kind}_splits" if family == "split" else f"{kind}_distribution_days"
            count = db.execute(f"""
                SELECT count(*) FROM {kind}_master m LEFT JOIN {kind}_event_coverage e
                    ON e.listing_id=m.listing_id AND e.event_family=?
                LEFT JOIN (SELECT DISTINCT listing_id FROM {events}) d ON d.listing_id=m.listing_id
                WHERE e.result IS NULL OR e.result IS NOT m.{family}_status OR
                      (e.result IN ('reported', 'partial')) != (d.listing_id IS NOT NULL)
            """, (family,)).fetchone()[0]
            if count:
                failed.append(f"{kind} {family} coverage mismatches: {count}")
        invalid_bounds = db.execute(f"""
            SELECT count(*) FROM {kind}_event_coverage
            WHERE result IN ('reported','none_reported','no_effective_split','no_eligible_events','partial')
              AND (start_date IS NULL OR end_date IS NULL OR date(start_date, '+0 days') IS NOT start_date
                   OR date(end_date, '+0 days') IS NOT end_date OR start_date > end_date OR end_date > ?)
        """, (meta["end"],)).fetchone()[0]
        if invalid_bounds:
            failed.append(f"{kind} invalid event coverage dates: {invalid_bounds}")
        splits, days = f"{kind}_splits", f"{kind}_distribution_days"
        total = db.execute(f"SELECT count(*) FROM {splits}").fetchone()[0]
        if str(total) != meta[kind + "_splits"]:
            failed.append(f"{kind} split count differs from metadata")
        duplicates = db.execute(f"""
            SELECT count(*) FROM (SELECT 1 FROM {splits} GROUP BY listing_id, ex_date HAVING count(*) > 1)
        """).fetchone()[0]
        if duplicates:
            failed.append(f"{kind} duplicate split dates: {duplicates}")
        for table, family, invalid in (
            (splits, "split", """split_ratio IS NULL OR split_ratio<=0 OR split_ratio>=1e999
                       OR numerator<=0 OR denominator<=0 OR split_ratio IS NOT (1.0*numerator/denominator)"""),
            (days, "dividend", """d.currency IS NULL OR conflicting_amounts IS NULL OR conflicting_amounts NOT IN (0,1)
                 OR (cash_per_share IS NULL) != conflicting_amounts OR cash_per_share < 0 OR cash_per_share >= 1e999"""),
        ):
            count = db.execute(f"""
                SELECT count(*) FROM {table} d LEFT JOIN listings l USING(listing_id)
                LEFT JOIN {kind}_event_coverage c ON c.listing_id=d.listing_id AND c.event_family=?
                WHERE l.listing_id IS NULL OR d.identifier IS NOT l.identifier
                    OR c.listing_id IS NULL OR ex_date NOT BETWEEN c.start_date AND c.end_date
                    OR date(ex_date, '+0 days') IS NOT ex_date OR ex_date IS NULL
                    OR ex_date NOT BETWEEN l.range_start AND l.range_end OR ex_date > ? OR {invalid}
            """, (family, meta["end"])).fetchone()[0]
            if count:
                failed.append(f"{table} invalid events: {count}")
        cash_count, cash_errors = db.execute(f"""
            WITH payments AS (
                SELECT listing_id, ex_date, currency, count(*) AS n, sum(amount_per_share) AS total,
                       min(amount_per_share) AS smallest, count(amount_per_share) AS amounts,
                       min(identifier) AS first_id, max(identifier) AS last_id, count(identifier) AS ids
                FROM {kind}_dividends GROUP BY listing_id, ex_date, currency
            )
            SELECT coalesce(sum(n),0), count(*) FILTER (
                WHERE d.components IS NOT n OR smallest<=0 OR amounts!=n OR total>=1e999
                   OR ids!=n OR first_id IS NOT d.identifier OR last_id IS NOT d.identifier
                   OR (d.conflicting_amounts=0 AND d.cash_per_share IS NOT total)
            ) FROM payments p LEFT JOIN {days} d USING(listing_id,ex_date,currency)
        """).fetchone()
        cash_key = "etf_distributions" if kind == "etf" else "stock_dividend_components"
        components = db.execute(f"SELECT coalesce(sum(components),0) FROM {days}").fetchone()[0]
        if cash_errors or cash_count != components or str(cash_count) != meta[cash_key]:
            failed.append(f"{kind} distribution components do not reconcile")
        stats = dict(db.execute(f"""
            SELECT count(*) AS distribution_days, count(*) FILTER(WHERE conflicting_amounts=1) AS cash_conflicts,
                   count(*) FILTER(WHERE d.currency IS NOT l.currency) AS currency_mismatches
            FROM {days} d JOIN listings l USING(listing_id)
        """).fetchone())
        for family, covered in COVERED.items():
            stats[family + "_coverage_for_review"] = db.execute(f"""
                SELECT count(*) FROM {kind}_event_coverage WHERE event_family=? AND
                  result NOT IN (?,?,?)
            """, (family, *covered)).fetchone()[0]
        for name, count in stats.items():
            if name != "distribution_days" and count:
                warnings.append(f"{kind} {name}: {count}")
        conflicts = [dict(r) for r in db.execute(f"""
            SELECT listing_id, ex_date, currency, components FROM {days}
            WHERE conflicting_amounts=1 ORDER BY ex_date, listing_id, currency
        """)]
        report["actions"][kind] = {"splits": total, "cash_components": cash_count,
                                   "withheld_cash_days": conflicts, **stats}
    late = db.execute("""
        SELECT count(*) FROM etf_master WHERE profile_as_of > ? OR fee_as_of > ? OR index_as_of > ?
    """, (meta["end"],) * 3).fetchone()[0]
    report["later_etf_profiles"] = late
    if late:
        warnings.append(f"ETF profiles with later fields, excluded from screens: {late}")
