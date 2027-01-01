"""Synthetic history release with 21 sessions per market and different holidays."""

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

START = "2026-04-01"
END = "2026-04-30"
UPDATED = "2026-05-01T01:00:00+00:00"


def create_snapshot(path: Path) -> None:
    """Create a small, self-contained copy of the tables needed by the reader."""
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE validation (test TEXT PRIMARY KEY, observed TEXT, expected TEXT, result TEXT);
            CREATE TABLE flag_definitions (bit INTEGER PRIMARY KEY, meaning TEXT);
            CREATE TABLE trading_calendar (country TEXT, trade_date TEXT, PRIMARY KEY(country,trade_date));
            CREATE TABLE sources (source_id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE listings (
                listing_id INTEGER PRIMARY KEY, identifier TEXT, symbol TEXT, mic TEXT,
                country TEXT, currency TEXT, asset_type TEXT, identity TEXT, range_start TEXT,
                range_end TEXT, first_date TEXT, last_date TEXT, row_count INTEGER, is_active_listing INTEGER
            );
            CREATE TABLE prices (
                listing_id INTEGER REFERENCES listings(listing_id), trade_date TEXT,
                open REAL, high REAL, low REAL, close REAL, volume REAL, adjusted_close REAL,
                adjustment_factor REAL, flags INTEGER, source_id INTEGER REFERENCES sources(source_id),
                PRIMARY KEY(listing_id,trade_date)
            ) WITHOUT ROWID;
        """)
        profile = ", profile_as_of TEXT, fee_as_of TEXT, index_as_of TEXT, asset_class TEXT, management_flag TEXT"
        for kind in ("etf", "stock"):
            db.executescript(f"""
                CREATE TABLE {kind}_master (
                    listing_id INTEGER PRIMARY KEY REFERENCES listings(listing_id),
                    identifier TEXT, country TEXT, currency TEXT, price_count INTEGER,
                    split_status TEXT, dividend_status TEXT{profile if kind == "etf" else ""}
                );
                CREATE TABLE {kind}_splits (
                    split_id INTEGER PRIMARY KEY, listing_id INTEGER REFERENCES {kind}_master(listing_id),
                    identifier TEXT, ex_date TEXT, numerator REAL, denominator REAL, split_ratio REAL
                );
                CREATE TABLE {kind}_dividends (
                    dividend_id INTEGER PRIMARY KEY, listing_id INTEGER REFERENCES {kind}_master(listing_id),
                    identifier TEXT, ex_date TEXT, currency TEXT, amount_per_share REAL
                );
                CREATE TABLE {kind}_distribution_days (
                    listing_id INTEGER REFERENCES {kind}_master(listing_id), identifier TEXT,
                    ex_date TEXT, currency TEXT, components INTEGER, cash_per_share REAL, conflicting_amounts INTEGER,
                    PRIMARY KEY(listing_id,ex_date,currency)
                );
                CREATE TABLE {kind}_event_coverage (
                    listing_id INTEGER REFERENCES {kind}_master(listing_id), event_family TEXT,
                    start_date TEXT, end_date TEXT, result TEXT, PRIMARY KEY(listing_id,event_family)
                );
            """)

        metadata = {
            "state": "assembled", "start": START, "end": END, "updated_utc": UPDATED,
            "kr_through": END, "us_through": END, "kr_final_session_quotes": "2",
            "us_final_session_quotes": "1", "daily_price_count": "63", "etf_listings": "2",
            "stock_listings": "1", "etf_price_count": "42", "stock_price_count": "21",
            "stock_splits": "0", "etf_splits": "0",
            "stock_dividend_components": "0", "etf_distributions": "0",
        }
        db.executemany("INSERT INTO metadata VALUES (?,?)", metadata.items())
        db.executemany("INSERT INTO validation VALUES (?,?,?,'pass')", [
            ("2026-04-29 | daily rows", "60", "60"), (END + " | daily rows", "63", "63"),
        ])
        db.executemany("INSERT INTO flag_definitions VALUES (?,?)", [
            (1, "No positive volume"), (2, "OHLC"), (4, "No adjusted close"),
            (8, "Identifier change"), (16, "Inferred interval"), (32, "KRX supplement"),
            (64, "Identity review"), (128, "Adjustment mismatch"),
        ])
        db.execute("INSERT INTO sources VALUES (1,'Synthetic')")
        for country, holiday in (("KR", 6), ("US", 3)):
            days = [date(2026, 4, day) for day in range(1, 31) if day != holiday]
            db.executemany("INSERT INTO trading_calendar VALUES (?,?)",
                           [(country, d.isoformat()) for d in days if d.weekday() < 5])
        db.executemany("""
            INSERT INTO listings VALUES (?,?,?,?,?,?,?,'matched',?,?,?,?,21,1)
        """, [
            (1, "000001.XKRX", "000001", "XKRX", "KR", "KRW", "ETF", START, END, START, END),
            (2, "TEST.ARCX", "TEST", "ARCX", "US", "USD", "ETF", START, END, START, END),
            (3, "000003.XKRX", "000003", "XKRX", "KR", "KRW", "Stock", START, END, START, END),
        ])
        db.execute("""
            INSERT INTO prices
            SELECT listing_id, trade_date, 100, 102, 98, 101,
                   90 + 10 * row_number() OVER (PARTITION BY listing_id ORDER BY trade_date),
                   101, 1, 0, 1
            FROM listings JOIN trading_calendar USING(country)
        """)
        db.execute("""
            INSERT INTO etf_master
            SELECT listing_id, identifier, country, currency, row_count, 'none_reported', 'none_reported',
                   ?, ?, ?, CASE WHEN country = 'KR' THEN '주식' ELSE 'Equity' END,
                   CASE WHEN country = 'KR' THEN 'passive' ELSE 'active' END
            FROM listings WHERE asset_type = 'ETF'
        """, (END, END, END))
        db.execute("""
            INSERT INTO stock_master
            SELECT listing_id, identifier, country, currency, row_count, 'none_reported', 'none_reported'
            FROM listings WHERE asset_type = 'Stock'
        """)
        for kind in ("etf", "stock"):
            for family in ("dividend", "split"):
                db.execute(f"""
                    INSERT INTO {kind}_event_coverage
                    SELECT listing_id, ?, ?, ?, 'none_reported' FROM {kind}_master
                """, (family, START, END))
