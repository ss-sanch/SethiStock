"""Run python -m unittest discover -s tests -p test_stock_details.py"""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient
import stock_details as detail


class Details(unittest.TestCase):
    def setUp(self):
        detail._cache.clear()
        app = FastAPI()
        app.include_router(detail.router)
        self.client = TestClient(app)

    def test_reporting_periods_and_missing(self):
        income = pd.DataFrame({"2025-12-31": [30, 0], "2024-12-31": [25, float("nan")]},
                              index=["Total Revenue", "Net Income"])
        balance = pd.DataFrame({"2024-12-31": [10], "2025-06-30": [8]}, index=["Total Debt"])
        self.assertEqual(detail.statements(income, balance, None), [
            {"end": "2024-12-31", "revenue": 25, "debt": 10},
            {"end": "2025-06-30", "debt": 8},
            {"end": "2025-12-31", "revenue": 30, "net": 0},
        ])

    def test_holders_and_cache(self):
        df = pd.DataFrame([{"Holder": "Example", "Date Reported": "2026-09-30",
                            "pctHeld": .067, "Shares": 500},
                           {"Holder": "Missing", "Date Reported": None, "Shares": 800}])
        with patch.object(detail.yf, "Ticker",return_value=SimpleNamespace(institutional_holders=df)) as factory:
            for t in ("EX", "ex"):
                payload = self.client.get("/api/details/"+t+"/holders").json()
                self.assertEqual(len(payload["rows"]), 1)
                self.assertAlmostEqual(payload["rows"][0]["pct"], 6.7)
            factory.assert_called_once_with("EX")

    def test_partial_quarter(self):
        stock = SimpleNamespace(quarterly_cashflow=pd.DataFrame({"2025-03-31": [-2]}, index=["Capital Expenditure"]))
        with patch.object(detail.yf, "Ticker",return_value=stock):
            payload = self.client.get("/api/details/EX/quarterly").json()
            self.assertEqual(payload["rows"], [{"end":"2025-03-31","capex":-2}])

    def test_invalid_and_retry(self):
        with patch.object(detail.yf, "Ticker",side_effect=RuntimeError()):
            self.assertEqual(self.client.get("/api/details/EX!/annual").status_code,400)
            self.assertEqual(self.client.get("/api/details/EX/foo").status_code,422)
            self.assertEqual(self.client.get("/api/details/EX/holders").status_code,503)
            self.assertFalse(detail._pending)
