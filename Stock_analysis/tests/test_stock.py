import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import yaml

from src import main
from src.analysis import assess, expected_session, material
from src.feeds import IST, ROOT, growth, safe_link


class Screen(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 26, 16, tzinfo=IST)
        self.rules = yaml.safe_load((ROOT / "config/rules.yaml").read_text())
        self.stock = {"name": "Example", "symbol": "EX", "sector": "IT services"}
        self.quote = {
            "date": "2026-12-24",
            "price": 80,
            "high": 120,
            "low": 78,
            "year_low": 78,
            "change": -1,
            "series": [[f"{year}-03-29", 100] for year in range(2022, 2026)],
        }
        self.f = {
            "quarter": "Sep 2026",
            "earnings": 40,
            "sales": 15,
            "profit": 7,
            "roe": 15,
            "debt": 0.2,
            "operating_cash": 80,
            "pe": 10,
            "peer": 20,
            "spot": 80,
            "annual_eps": {f"Mar {year}": 5 for year in range(2022, 2026)},
        }
        self.news = [
            {
                "title": "Example opens an office",
                "date": "2026-12-23",
                "source": "Example",
                "url": "https://example.org",
            }
        ]

    def run_screen(self):
        return assess(
            self.stock, self.quote, self.f, self.news, None, None, self.now, self.rules
        )

    def test_discount_and_growth(self):
        r = self.run_screen()
        self.assertEqual(r["status"], "Invest")
        self.assertEqual(r["update"], "All normal")
        self.assertIn("Near record low", r["tags"])

    def test_high_veto(self):
        self.quote["high"] = 81
        self.assertEqual(self.run_screen()["status"], "Avoid buying")

    def test_low_is_not_sufficient(self):
        self.f["annual_eps"] = {}
        self.assertEqual(self.run_screen()["status"], "Get ready")
        self.f["profit"] = -22
        self.assertEqual(self.run_screen()["status"], "Review")

    def test_premium(self):
        self.f["pe"] = 28
        self.assertEqual(self.run_screen()["status"], "Avoid buying")

    def test_big_fall(self):
        self.quote["change"] = -6
        self.assertEqual(self.run_screen()["status"], "Review")

    def test_missing_and_stale(self):
        self.news = None
        self.assertEqual(self.run_screen()["update"], "News unavailable")
        self.news = [{"date": "2025-03-03"}]
        self.assertEqual(self.run_screen()["status"], "Unavailable")
        self.quote = None
        self.f = {}
        self.assertEqual(self.run_screen()["status"], "Unavailable")

    def test_holiday(self):
        self.assertEqual(
            str(expected_session(self.now, self.rules["holidays"])), "2026-12-24"
        )
        self.quote["date"] = "2026-12-23"
        self.assertEqual(self.run_screen()["status"], "Unavailable")

    def test_discontinuous_quarters(self):
        self.assertEqual(
            growth(["100", "60", "150"], ["Sep 2025", "Jun 2026", "Sep 2026"]), 50
        )
        self.assertIsNone(growth(["100", "150"], ["Mar 2026", "Sep 2026"]))

    def test_news_risk(self):
        self.news[0]["title"] = "Example under probe"
        self.assertEqual(self.run_screen()["status"], "Review")

    def test_news_disambiguation(self):
        self.news[0]["title"] = "GST amendment penalties and ITC refunds"
        self.assertFalse(
            material(
                {"name": "ITC", "symbol": "ITC"}, self.news, [], self.now.date(), 7
            )
        )

    def test_safety(self):
        self.assertIsNone(safe_link("javascript:alert(1)"))
        self.assertNotIn(
            "</script><script>alert",
            main.render({"title": "</script><script>alert(1)"}),
        )

    def test_full_failure_preserves_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "latest.json"
            path.write_text('{"stocks":[]}')
            with (
                patch.object(main, "LATEST", path),
                patch.object(main, "get", return_value=None),
                patch("builtins.print"),
                self.assertRaises(RuntimeError),
            ):
                main.analyse()
            self.assertEqual(json.loads(path.read_text()), {"stocks": []})
