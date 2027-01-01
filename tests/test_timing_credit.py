"""Credit risk appetite on a temporary US close calendar. No external data."""

import math
import sqlite3
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm import timing_credit, timing_data

try:
    from tuna_farm import timing_stocks
except ImportError:
    timing_stocks = None


@unittest.skipIf(timing_stocks is None, "NumPy is required for the market timing reader")
class CreditReturnTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_credit.sqlite"
        start = date(2025, 1, 6)
        self.days = [(start+timedelta(days=i)).isoformat() for i in range(90) if i % 7 < 5]
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY,symbol,mic,country,currency,asset_type,isin,cusip);
                CREATE TABLE identifier_periods(period_id PRIMARY KEY,listing_id,symbol,mic,currency,
                                                asset_type,isin,cusip,first_session,last_session);
                CREATE TABLE prices(listing_id,period_id,trade_date,open,high,low,close,adjusted_close,
                                    adjustment_factor,lookup_ok,action_bounded,volume);
                CREATE INDEX dates ON prices(trade_date);
            """)
            for i, ticker, mic, isin in ((1, "HYG", "ARCX", "US4642885135"),
                                         (2, "VCSH", "XNAS", "US92206C4096")):
                identity = ticker, mic, "USD", "ETF", isin, isin[2:11]
                db.execute("INSERT INTO periods VALUES(?,?,?,'US',?,?,?,?)", (i, *identity))
                db.execute("INSERT INTO identifier_periods VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (i, i, *identity, self.days[0], self.days[-1]))
                for k, day in enumerate(self.days):
                    # Split in HYG's raw close midway through the first month.
                    factor = 2 if i == 1 and k < 12 else 1
                    change = .003*min(k, 30) - .004*max(k-30, 0) if i == 1 else .001*k
                    adjusted = 100*math.exp(change)
                    close = adjusted*factor
                    db.execute("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,?,1,1,1000)",
                               (i, i, day, close, close, close, close, adjusted, factor))
            db.commit()

    def edit(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(sql, params)
            db.commit()

    def read(self, pos=-1, panel=None):
        return timing_credit.series(panel or timing_data.load_panel(self.home), self.days[pos], home=self.home)

    def test_one_month_log_difference_has_correct_sign_scale_and_warmup(self):
        before = self.path.read_bytes()
        result = self.read()
        self.assertEqual(result["dates"], self.days)
        self.assertEqual(result["values"][:21], [None]*21)
        self.assertAlmostEqual(result["values"][21], .002*21)
        self.assertAlmostEqual(result["values"][-1], -.005*21)
        self.assertEqual(result["reason"], "")
        self.assertEqual(self.read(21)["values"], result["values"][:22])
        self.assertTrue(self.read(20)["reason"])
        self.assertIn("로그수익률", result["label"])
        self.assertIn("OAS", result["faq"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_no_bridge_across_internal_gap_or_carry_forward_at_cutoff(self):
        self.edit("DELETE FROM prices WHERE listing_id=2 AND trade_date=?", self.days[25])
        result = self.read()
        self.assertIsNotNone(result["values"][24])
        self.assertEqual(result["values"][25:47], [None]*22)
        self.assertIsNotNone(result["values"][47])
        prior = self.read(46)
        self.assertEqual(prior["dates"], self.days[:47])
        self.assertEqual(prior["values"], result["values"][:47])
        self.assertTrue(prior["reason"])
        self.assertFalse(self.read(47)["reason"])

    def test_duplicate_or_unverified_prices_do_not_contaminate_earlier_dates(self):
        prior = self.read(24)
        self.edit("UPDATE prices SET action_bounded=0 WHERE listing_id=1 AND trade_date=?", self.days[25])
        self.edit("UPDATE prices SET adjustment_factor=100 WHERE listing_id=2 AND trade_date=?", self.days[27])
        self.edit("UPDATE prices SET volume=0 WHERE listing_id=1 AND trade_date=?", self.days[29])
        self.edit("INSERT INTO prices SELECT * FROM prices WHERE listing_id=2 AND trade_date=?", self.days[31])
        self.assertEqual(self.read(24), prior)
        self.assertEqual(self.read()["values"][25:53], [None]*28)
        self.assertIsNotNone(self.read()["values"][53])

    def test_reused_symbol_and_identifier_change_cannot_supply_a_continuous_pair(self):
        self.edit("INSERT INTO identifier_periods SELECT 3,listing_id,symbol,mic,currency,asset_type,"
                  "isin,cusip,?,last_session FROM identifier_periods WHERE period_id=1", self.days[25])
        self.edit("UPDATE identifier_periods SET last_session=? WHERE period_id=1", self.days[24])
        self.edit("UPDATE prices SET period_id=3 WHERE listing_id=1 AND trade_date>=?", self.days[25])
        result = self.read()
        self.assertEqual(result["values"][25:46], [None]*21)
        self.assertIsNotNone(result["values"][46])
        self.edit("UPDATE identifier_periods SET isin='US0000000000' WHERE period_id=3")
        self.assertIsNone(self.read()["values"][-1])
        self.edit("UPDATE periods SET isin='US0000000000' WHERE listing_id=1")
        result = self.read()
        self.assertEqual(result["values"], [None]*len(self.days))
        self.assertTrue(result["reason"])

    def test_missing_calendar_session_changed_source_and_invalid_date_are_withheld(self):
        panel = timing_data.load_panel(self.home)
        incomplete = dict(panel, dates=self.days[:25]+self.days[26:])
        self.assertFalse(any(self.read(panel=incomplete)["values"]))
        self.edit("UPDATE prices SET volume=10")
        stale = self.read(panel=panel)
        self.assertEqual(stale["values"], [None]*len(self.days))
        self.assertTrue(stale["reason"])
        self.assertTrue(timing_credit.series(panel, "invalid", home=self.home)["reason"])
        self.assertIsNotNone(self.read()["values"][-1])
        self.path.with_name(self.path.name + "-journal").touch()
        self.assertTrue(self.read(panel=panel)["reason"])
