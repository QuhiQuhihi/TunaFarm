"""Read-only research index for analysts. Each immutable source version lives beside the index."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .idea_inbox import _private_path

_SCHEMA = """
CREATE TABLE provenance (dashboard_version TEXT, market_audit TEXT, market_snapshot TEXT,
                         market_first_seen TEXT, generated_at TEXT, refresh_status TEXT);
CREATE TABLE roster (theme TEXT, source_date TEXT, source_time TEXT, source_revision TEXT, source_url TEXT,
                     role TEXT, symbol TEXT, identifier TEXT, listing_id INTEGER,
                     market TEXT, layer TEXT, company TEXT, issuer_id TEXT, PRIMARY KEY(theme,symbol));
CREATE TABLE coverage (theme TEXT, trade_date TEXT, symbol TEXT, observed INTEGER CHECK (observed IN (0,1)),
                       PRIMARY KEY(theme,trade_date,symbol),FOREIGN KEY(theme,symbol) REFERENCES roster(theme,symbol));
CREATE TABLE fact (symbol TEXT, issuer_id TEXT, source TEXT, period_start TEXT, period_end TEXT,
                   period_kind TEXT, filed TEXT, accepted_at TEXT, available_at TEXT, acquired_at TEXT,
                   accession TEXT, metric TEXT, concept TEXT, value NUMERIC, unit TEXT,
                   source_url TEXT, source_version TEXT, original_fields TEXT);
CREATE INDEX fact_dates ON fact(symbol,metric,period_end,filed);
CREATE TABLE peer (theme TEXT, symbol TEXT PRIMARY KEY, name TEXT, market TEXT, currency TEXT);
CREATE TABLE price (symbol TEXT REFERENCES peer, trade_date TEXT, nav REAL, close REAL, aum_krw INTEGER,
                    units INTEGER, source TEXT, aum_source TEXT, units_source TEXT, PRIMARY KEY(symbol,trade_date));
CREATE TABLE disclosure (id INTEGER PRIMARY KEY, symbol TEXT REFERENCES peer, as_of TEXT,
                         kind TEXT, date_basis TEXT, filed TEXT, accepted_at TEXT, acquired_at TEXT, version TEXT,
                         source TEXT, UNIQUE(symbol,as_of,version));
CREATE TABLE constituent (disclosure_id INTEGER REFERENCES disclosure, security_id TEXT, name TEXT,
                          asset_class TEXT, weight_pct REAL, original_fields TEXT);
CREATE INDEX members_by_disclosure ON constituent(disclosure_id);
CREATE VIEW peer_members AS
    SELECT p.theme,p.name AS fund,p.symbol,d.as_of,d.kind,d.date_basis,d.filed,d.accepted_at,
           d.acquired_at,d.version,c.security_id,c.name,c.asset_class,c.weight_pct,d.source
    FROM disclosure d JOIN peer p USING(symbol) JOIN constituent c ON c.disclosure_id=d.id;
"""


def _encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def _index(db, version, view, universe, facts, kr, holdings):
    db.executescript("PRAGMA foreign_keys=ON;" + _SCHEMA)
    db.execute(
        "INSERT INTO provenance VALUES(?,?,?,?,?,?)",
        (
            version,
            universe["audit_id"],
            universe["snapshot"],
            universe["first_seen"],
            view["updated_at"],
            _encode(view["sources"]),
        ),
    )
    for theme, info in view["cases"].items():
        item = universe["cases"][theme]
        for member in info["roster"]:
            statement = member["statement"] or {}
            db.execute(
                "INSERT INTO roster VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    theme,
                    item["source_date"],
                    item["source_time"],
                    item["source_version"],
                    item["source_url"],
                    member["role"],
                    member["symbol"],
                    member["identifier"],
                    member["listing_id"],
                    member["country"],
                    member["layer"],
                    statement.get("name"),
                    statement.get("id"),
                ),
            )
        for dates in item["observations"].values():
            for entry in dates:
                if entry["date"] <= item["source_date"]:
                    raise ValueError("시장 지도 이전 자료")
                db.executemany(
                    "INSERT INTO coverage VALUES(?,?,?,?)",
                    (
                        (theme, entry["date"], symbol, observed)
                        for observed, key in ((1, "observed"), (0, "missing"))
                        for symbol in entry[key]
                    ),
                )
        us = info["us"]
        db.execute(
            "INSERT INTO peer VALUES(?,?,?,?,?)",
            (theme, us, info["us_name"], "US", "USD"),
        )
        db.executemany(
            "INSERT INTO price(symbol,trade_date,close,source) VALUES(?,?,?,?)",
            ((us, p["date"], p["close"], p["source"]) for p in item["us_prices"]),
        )
        for code in info["kr"]:
            fund = kr["funds"][code]
            db.execute(
                "INSERT INTO peer VALUES(?,?,?,?,?)",
                (theme, code, fund["name"], "KR", "KRW"),
            )
            db.executemany(
                "INSERT INTO price VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    (
                        code,
                        p["date"],
                        p["nav"],
                        p["market_price"],
                        p["aum_krw"],
                        p["units"],
                        p["source"],
                        p.get("aum_source"),
                        p.get("units_source"),
                    )
                    for p in fund["prices"]
                ),
            )
            for report in fund["baskets"]:
                idx = db.execute(
                    "INSERT INTO disclosure VALUES(NULL,?,?,?,?,?,?,?,?,?)",
                    (
                        code,
                        report["date"],
                        "pcf",
                        report["date_basis"],
                        None,
                        None,
                        report.get("acquired_at"),
                        report.get("source_sha"),
                        report["source"],
                    ),
                ).lastrowid
                db.executemany(
                    "INSERT INTO constituent VALUES(?,?,?,?,?,?)",
                    (
                        (
                            idx,
                            row["security_id"],
                            row["name"],
                            row["kind"],
                            row["weight_pct"],
                            _encode(row),
                        )
                        for row in report["rows"]
                    ),
                )
    for h in holdings:
        idx = db.execute(
            "INSERT INTO disclosure VALUES(NULL,?,?,?,?,?,?,?,?,?)",
            (
                h["ticker"],
                h["as_of"],
                "holdings",
                "reported",
                h["filed_on"],
                h["accepted_at"],
                h["acquired_at"],
                h["accession"],
                h["url"],
            ),
        ).lastrowid
        db.executemany(
            "INSERT INTO constituent VALUES(?,?,?,?,?,?)",
            (
                (
                    idx,
                    r["isin"],
                    r["name"],
                    r["asset_class"],
                    r["weight_pct"],
                    _encode(r),
                )
                for r in h["rows"]
            ),
        )
    for symbol, issuer_id, source, rows, acquired, revision in facts:
        db.executemany(
            "INSERT INTO fact VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                (
                    symbol,
                    issuer_id,
                    source,
                    r["start"],
                    r["end"],
                    r["period_kind"],
                    r["filed"],
                    r.get("accepted_at"),
                    r.get("available_at"),
                    acquired,
                    r["accession"],
                    r["metric"],
                    r["concept"],
                    r["value"],
                    r["unit"],
                    r["source_url"],
                    revision,
                    _encode(r),
                )
                for r in rows
            ),
        )
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("조회용 인덱스 확인 필요")


def publish(folder: Path, *args):
    path = _private_path(folder / "current.sqlite")
    temp = _private_path(folder / ("build-" + uuid4().hex + ".sqlite"))
    try:
        with closing(sqlite3.connect(temp)) as db, db:
            _index(db, *args)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
