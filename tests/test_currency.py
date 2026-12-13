"""Amounts in the right currency: Yahoo mixes the trading and the reporting currency in some fields (ta_common)."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skill" / "scripts"

# PDD on 2026-12-13: trades in USD, reports in CNY. Yahoo's own enterprise value was -321.8bn: the USD market cap
# less the CNY cash.
PDD = {"longName": "PDD Holdings", "currency": "USD", "financialCurrency": "CNY", "currentPrice": 91.52,
       "marketCap": 130.27e9, "totalDebt": 4.78e9, "totalCash": 455.38e9, "totalRevenue": 450.84e9,
       "ebitda": 105.21e9, "enterpriseValue": -321.8e9, "enterpriseToRevenue": -0.71, "enterpriseToEbitda": -3.06,
       "priceToSalesTrailing12Months": 0.289, "trailingPE": 10.1, "priceToBook": 1.81}
RATE = 0.1498  # USD per CNY


class CurrencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if importlib.util.find_spec("yfinance") is None:
            raise unittest.SkipTest("the data packages are not installed (python -m desk deps)")
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import ta_common
        import ta_sources
        cls.ta, cls.src = ta_common, ta_sources

    def fixed(self, profile=PDD, rate=RATE):
        with patch.object(self.ta, "fx_rate", lambda a, b: rate):
            return self.ta.one_currency(dict(profile))

    def test_mixed_currency_values_are_recomputed_in_the_trading_currency(self):
        out = self.fixed()
        ev = 130.27e9 + (4.78e9 - 455.38e9) * RATE
        self.assertAlmostEqual(out["enterpriseValue"] / 1e9, ev / 1e9, places=6)  # about +62.8bn, not -321.8bn
        self.assertAlmostEqual(out["enterpriseToRevenue"], ev / (450.84e9 * RATE), places=6)
        self.assertAlmostEqual(out["enterpriseToEbitda"], ev / (105.21e9 * RATE), places=6)
        self.assertAlmostEqual(out["priceToSalesTrailing12Months"], 130.27e9 / (450.84e9 * RATE), places=6)
        self.assertEqual((out["trailingPE"], out["priceToBook"]), (10.1, 1.81))  # per-share ratios are consistent
        self.assertIn("recomputed in USD", out["_currency_note"])

    def test_one_currency_profiles_are_left_alone(self):
        same = {"currency": "CNY", "financialCurrency": "CNY", "enterpriseValue": 1.0, "enterpriseToRevenue": 2.0}
        self.assertIs(self.ta.one_currency(same), same)

    def test_without_an_exchange_rate_the_mixed_values_are_left_out(self):
        out = self.fixed(rate=None)
        for key in self.ta.MIXED:
            self.assertNotIn(key, out)
        self.assertIn("no CNY->USD exchange rate", out["_currency_note"])
        self.assertEqual(out["trailingPE"], 10.1)

    def test_negative_ebitda_gives_no_ev_multiple(self):
        out = self.fixed({**PDD, "ebitda": -5e9})
        self.assertIsNone(out["enterpriseToEbitda"])

    def test_the_profile_says_which_currency_each_amount_is_in(self):
        fixed = self.fixed()
        with patch.object(self.src, "info", lambda symbol: fixed):
            text = self.src.profile("PDD")
        self.assertIn("| Enterprise value, USD | 62.77B |", text)
        self.assertIn("| Market cap, USD | 130.27B |", text)
        self.assertIn("| Revenue (TTM), CNY | 450.84B |", text)
        self.assertIn("| Total cash, CNY | 455.38B |", text)
        self.assertIn("trades in USD and reports in CNY", text)
        self.assertIn("Enterprise value, EV/Revenue, EV/EBITDA and price to sales recomputed in USD", text)


if __name__ == "__main__":
    unittest.main()
