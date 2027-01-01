"""Issuer links for distinct Korean share classes in a synthetic market snapshot."""
import unittest

if __package__:
    from .market_preferred import link
else:
    from market_preferred import link


def sample(cik=None):
    common = dict(country="KR", mic="XKRX", asset_type="Stock", symbol="111110",
                  name="Example", cik=cik, identity="matched", first_date="2022-01-03",
                  last_date="2026-12-24", range_start="2022-01-01", range_end="2026-12-24",
                  listing_source="KRX KIND", source_url="https://kind.krx.co.kr/list",
                  reference_name="Example", is_active_listing=1, issuer_id="00000123",
                  job="kr-00000123", reason="candidate")
    preferred = dict(common, asset_type="Preferred", symbol="111115", name="example - PRF A",
                     reference_name="example - PRF A", listing_source="Xignite",
                     source_url="Xignite GlobalHistorical v3 ListSymbols", job=None,
                     reason="no_verified_identifier")
    del preferred["issuer_id"]
    return common, preferred


class PreferredTest(unittest.TestCase):
    def test_direct_and_inferred_preserve_listing_and_dates(self):
        for cik, method in [(None, "preferred_inferred"), ("0000000111", "preferred_cik")]:
            stock, pref = sample(cik)
            original = pref.copy()
            link([pref, stock])
            link([stock, pref])
            self.assertEqual(pref, dict(original, issuer_id="00000123", job="kr-00000123",
                                        reason="candidate", issuer_link=method))
            self.assertEqual(stock, sample(cik)[0])

    def test_delisted_and_date_boundary(self):
        stock, pref = sample()
        pref.update(name="Example - PFS Series 1", symbol="11111K", is_active_listing=0,
                    listing_source="KRX KIND", source_url="https://kind.krx.co.kr/external/1",
                    reference_name="예시우", last_date="2022-01-03")
        link([stock, pref])
        self.assertEqual(pref["issuer_link"], "preferred_inferred")

    def test_incomplete_or_conflicting_evidence(self):
        for index, updates in [
            (0, dict(issuer_id="00000456")), (0, dict(issuer_id=None)), (0, dict(job=None)),
            (0, dict(first_date="2022-01-04")), (0, dict(last_date="2026-12-23")),
            (1, dict(first_date="2022-02-30")), (1, dict(last_date=None)),
            (1, dict(range_start="2022-01-04")), (1, dict(identity="KRX")),
            (1, dict(name="예시3우선주")), (1, dict(symbol="11111A")), (1, dict(mic="XKOS")),
            (1, dict(cik="0000000111")), (0, dict(cik="0000000111")),
            (0, dict(listing_source=None)), (1, dict(reference_name="Other")),
            (0, dict(source_url="https://kind.krx.co.kr.example.com/")),
            (1, dict(issuer_id="00000999")), (1, dict(country="US")),
        ]:
            with self.subTest(index=index, updates=updates):
                rows = sample()
                rows[index].update(updates)
                before = rows[1].copy()
                link(rows)
                self.assertEqual(rows[1], before)
        for key in ("cik", "source_url", "range_end", "first_date"):
            stock, pref = sample()
            del pref[key]
            link([stock, pref])
            self.assertNotIn("issuer_link", pref)

    def test_ambiguous_issuer_name_code_or_cik(self):
        for key, value in [("issuer_id", "00000123"), ("symbol", "111110"),
                           ("name", "EXAMPLE"), ("cik", "0000000111")]:
            stock, pref = sample("0000000111")
            other = dict(stock, symbol="222220", name="Other", issuer_id="00000456",
                         job="kr-00000456", cik=None)
            other[key] = value
            link([stock, pref, other])
            self.assertNotIn("issuer_link", pref)
