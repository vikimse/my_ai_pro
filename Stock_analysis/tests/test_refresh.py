import json
import unittest
from datetime import datetime
from unittest.mock import patch

from src.feeds import IST, prices


class QuoteTest(unittest.TestCase):
    def setUp(self):
        self.days = [
            int(datetime(2026, 12, d, 10, tzinfo=IST).timestamp()) for d in (23, 24, 28)
        ]
        self.meta = {
            "symbol": "DEMO.NS",
            "currency": "INR",
            "dataGranularity": "1d",
            "regularMarketTime": self.days[-1] + 120,
            "regularMarketPrice": 105,
        }
        self.bars = {
            "close": [95, 100, None],
            "low": [94, 99, 101],
            "high": [97, 101, 106],
        }

    def quote(self):
        data = {
            "meta": self.meta,
            "timestamp": self.days,
            "indicators": {"quote": [self.bars]},
        }
        with patch(
            "src.feeds.fetch", return_value=json.dumps({"chart": {"result": [data]}})
        ):
            return prices("DEMO")

    def test_current_quote_fills_missing_close(self):
        result = self.quote()
        self.assertEqual(result["series"][-1], ["2026-12-28", 105])
        self.assertEqual(result["change"], 5)
        self.assertEqual(result["quoted_at"], "2026-12-28T10:02:00+05:30")

    def test_earlier_price_is_not_replaced(self):
        self.assertEqual(self.quote()["series"][-2], ["2026-12-24", 100])

    def test_session_mismatch(self):
        self.meta["regularMarketTime"] += 86400
        with self.assertRaises(ValueError):
            self.quote()

    def test_price_outside_daily_range(self):
        self.meta["regularMarketPrice"] = 200
        with self.assertRaises(ValueError):
            self.quote()


class PublishTest(unittest.TestCase):
    def test_public_report_only_contains_public_fields(self):
        from src.publish import public_report

        report = {
            "stocks": [
                {
                    "symbol": "DEMO",
                    "status": "Hold",
                    "quantity": 50,
                    "cost": 20,
                    "gain": 2,
                    "value": 1020,
                    "notes": "private",
                }
            ],
            "market": {"date": "2026-12-28"},
            "stamp": "test",
            "generated": "2026-12-29T06:10:00+05:30",
            "news_days": 7,
        }
        result = public_report(report)
        self.assertEqual(result["stocks"], [{"symbol": "DEMO", "status": "Hold"}])
        self.assertEqual(report["stocks"][0]["quantity"], 50)

    def test_no_unusable_publication(self):
        from src.publish import public_report

        with self.assertRaises(ValueError):
            public_report(
                {
                    "market": {"date": "2026-12-28"},
                    "stocks": [{"status": "Unavailable"}],
                }
            )
