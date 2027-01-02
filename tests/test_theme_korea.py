"""Small dated KRW fixture. No connection to an analyst's local archive."""
import hashlib
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import theme_korea as kr


@unittest.skipIf(np is None, "NumPy is required for stock SVD")
class KoreaMatrixTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "KR_stocks_ETFs_ISIN_MIC_CA_fixture.sqlite"
        self.days = ("2025-03-04", "2025-03-05", "2025-03-06", "2025-03-07")
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY, symbol, isin, mic, asset_type, first_session, last_session);
                CREATE TABLE daily_master(listing_id, trade_date, symbol, isin, mic, asset_type, kr_name, currency,
                                          has_price, has_trade);
                CREATE TABLE prices(listing_id, trade_date, close, volume, split_ratio, adjusted_close);
                CREATE TABLE ca_events(old_listing_id, new_listing_id, event_date, action_type, split_ratio,
                                       old_symbol, old_isin, old_mic, old_type, new_symbol, new_isin, new_mic, new_type);
            """)
            for listing, symbol, isin, mic, kind, name, raw, adjusted in (
                (1, "069500", "KR7069500007", "XKRX", "ETF", "기준 ETF", [50, 51, 49, 50], [48, 49, 49, 50]),
                (2, "000010", "KR7000010000", "XKOS", "Stock", "분할", [100, 104, 27, 25], [25, 26, 27, 25]),
                (3, "0001A0", "KR70001A0001", "XKRX", "Stock", "배당", [100, 99, 98, 99], [99, 98, None, 99]),
                (4, "000015", "KR7000015000", "XKRX", "Preferred", "우선주", [1]*4, [1]*4),
            ):
                ids = symbol, isin, mic, kind
                db.execute("INSERT INTO periods VALUES(?,?,?,?,?,?,?)", (listing, *ids, self.days[0], self.days[-1]))
                for i, day in enumerate(self.days):
                    db.execute("INSERT INTO daily_master VALUES(?,?,?,?,?,?,?,'KRW',1,1)", (listing, day, *ids, name))
                    ratio = 4 if listing == 2 and i == 2 else None
                    db.execute("INSERT INTO prices VALUES(?,?,?,100,?,?)", (listing, day, raw[i], ratio, adjusted[i]))
                if listing in (1, 2, 3):
                    change = ("ratio", 4) if listing == 2 else ("cash", None)
                    db.execute("INSERT INTO ca_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (listing, listing, self.days[2], *change, *ids, *ids))
            db.commit()

    def update(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)
            db.commit()

    def read(self, days=None):
        path, stamp, digest = kr.source(self.home)
        self.assertEqual(digest, hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(kr.calendar(path, stamp), self.days)
        return kr.quotes(path, stamp, self.days if days is None else days)

    def test_share_adjustment_before_sampling_and_no_cash_reinvestment(self):
        before = self.path.read_bytes()
        n, stocks, prices, reference = self.read()
        self.assertEqual(n, 2)
        self.assertEqual([(s["symbol"], s["name"]) for s in stocks], [("000010", "분할"), ("0001A0", "배당")])
        np.testing.assert_array_equal(reference, [50, 51, 49, 50])
        np.testing.assert_array_equal(prices, [[25, 26, 27, 25], [100, 99, 98, 99]])
        # The foreign exchange has a holiday on the domestic split date.
        _, _, common, _ = self.read(self.days[:2] + self.days[-1:])
        np.testing.assert_array_equal(common[0], [25, 26, 25])
        _, _, prior, _ = self.read(self.days[:2])
        np.testing.assert_array_equal(prior[0], [100, 104])
        self.assertEqual(before, self.path.read_bytes())

    def test_unresolved_actions_and_mismatched_split_direction_are_excluded(self):
        self.update("UPDATE prices SET adjusted_close=104 WHERE listing_id=2 AND trade_date='2025-03-05'")
        self.assertEqual([s["symbol"] for s in self.read()[1]], ["0001A0"])
        self.update("""
            UPDATE prices SET adjusted_close=26 WHERE listing_id=2 AND trade_date='2025-03-05';
            DELETE FROM ca_events WHERE action_type='ratio';
            UPDATE ca_events SET action_type='merger' WHERE old_listing_id=3;
        """)
        self.assertEqual(self.read()[2].shape, (0, 4))

    def test_duplicate_or_missing_data_on_a_session_not_in_the_common_axis(self):
        self.update("""
            INSERT INTO prices VALUES(2, '2025-03-05', 100, 0, NULL, NULL);
            UPDATE daily_master SET has_trade=0 WHERE listing_id=3 AND trade_date='2025-03-05';
        """)
        self.assertEqual(self.read(self.days[::2])[1], [])
        self.update("DELETE FROM prices WHERE listing_id=1 AND trade_date='2025-03-05'")
        with self.assertRaisesRegex(ValueError, "069500"):
            self.read(self.days[::2])

    def test_period_must_cover_entire_window_and_duplicate_symbol_is_ambiguous(self):
        self.update("UPDATE periods SET first_session='2025-03-05' WHERE listing_id=2")
        n, stocks, _, _ = self.read()
        self.assertEqual(n, 2)
        self.assertEqual([s["symbol"] for s in stocks], ["0001A0"])
        self.update("""
            INSERT INTO daily_master VALUES(5, '2025-03-07', '0001A0', 'KR70001A0001', 'XKOS',
                                            'Stock', '중복', 'KRW', 1, 1);
        """)
        self.assertEqual(self.read()[1], [])

    def test_identity_mismatch_rejected_without_splicing_and_snapshot_pinned(self):
        path, stamp, _ = kr.source(self.home)
        self.update("""
            UPDATE daily_master SET mic='XKRX' WHERE listing_id=2 AND trade_date='2025-03-05';
            UPDATE daily_master SET currency='USD' WHERE listing_id=3 AND trade_date='2025-03-06';
        """)
        with self.assertRaises(ValueError):
            kr.quotes(path, stamp, self.days)
        self.assertEqual(self.read()[1], [])
        for invalid in ((), self.days[::-1], self.days*2, ("2025-03-01",)):
            with self.subTest(days=invalid), self.assertRaises(ValueError):
                self.read(invalid)
        self.path.with_name(self.path.name+"-wal").touch()
        with self.assertRaises(ValueError):
            kr.source(self.home)
