"""Select dated statement and ownership fields without padding missing values."""
import math
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
import pandas as pd
import yfinance as yf

router = APIRouter()
INCOME = {
    "revenue": "Total Revenue", "cost": "Cost Of Revenue", "gross": "Gross Profit",
    "rd": "Research And Development", "selling": "Selling General And Administration",
    "opex": "Operating Expense", "operating": "Operating Income", "ebitda": "EBITDA",
    "interest": "Interest Expense", "pretax": "Pretax Income", "tax": "Tax Provision",
    "net": "Net Income", "eps": "Diluted EPS"
}
BALANCE = {
    "cash": "Cash And Cash Equivalents", "inventory": "Inventory", "receivables": "Receivables",
    "currentAssets": "Current Assets", "ppe": "Net PPE", "goodwill": "Goodwill",
    "assets": "Total Assets", "payables": "Accounts Payable", "currentLiabilities": "Current Liabilities",
    "longDebt": "Long Term Debt", "debt": "Total Debt",
    "liabilities": "Total Liabilities Net Minority Interest", "equity": "Stockholders Equity",
    "shares": "Ordinary Shares Number"
}
CASH = {
    "ocf": "Operating Cash Flow", "da": "Depreciation And Amortization",
    "sbc": "Stock Based Compensation", "wc": "Change In Working Capital",
    "investing": "Investing Cash Flow", "capex": "Capital Expenditure",
    "acquisitions": "Net Business Purchases", "financing": "Financing Cash Flow",
    "buybacks": "Repurchase Of Capital Stock", "dividends": "Cash Dividends Paid",
    "issued": "Issuance Of Debt", "repaid": "Repayment Of Debt",
    "netCash": "Changes In Cash"
}


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError, OverflowError):
        return None


def statements(income, balance, cash):
    # Independent fiscal calendars can have missing or shuffled periods.
    points = {}
    for frame, mapping in ((income, INCOME), (balance, BALANCE), (cash, CASH)):
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        for col, series in frame.items():
            date = pd.to_datetime(col, errors="coerce")
            if pd.isna(date):
                continue
            end = date.date().isoformat()
            for key, label in mapping.items():
                value = number(series.get(label))
                if value is not None:
                    points.setdefault(end, {"end": end})[key] = value
    return [points[k] for k in sorted(points)]


def holders(frame):
    if not isinstance(frame, pd.DataFrame):
        return []
    rows = []
    for _, row in frame.head(20).iterrows():
        name = row.get("Holder")
        date = pd.to_datetime(row.get("Date Reported"), errors="coerce")
        shares = number(row.get("Shares"))
        fraction = number(row.get("pctHeld"))
        if not isinstance(name, str) or not name.strip() or pd.isna(date) or not shares or shares < 0:
            continue
        rows.append({"name": name[:160], "end": date.date().isoformat(), "shares": shares,
                     "pct": 100 * fraction if fraction is not None and 0 <= fraction <= 1 else None})
    return sorted(rows, key=lambda item: -item["shares"])


_cache = OrderedDict()
_lock = threading.Lock()
_slots = threading.BoundedSemaphore(3)
_pending = set()


@router.get("/api/details/{ticker}/{kind}")
def details(ticker: str, kind: Literal["annual", "quarterly", "holders"]):
    ticker = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,18}", ticker):
        raise HTTPException(400, "Unsupported ticker")
    key = (ticker, kind)
    with _lock:
        saved = _cache.get(key)
        if saved and time.monotonic() < saved[0]:
            return saved[1]
        if key in _pending or not _slots.acquire(blocking=False):
            raise HTTPException(503, "Busy, please retry shortly")
        _pending.add(key)
    try:
        stock = yf.Ticker(ticker)
        if kind == "holders":
            rows = holders(stock.institutional_holders)
        else:
            prefix = "quarterly_" if kind == "quarterly" else ""
            frames = []
            for name in ("financials", "balance_sheet", "cashflow"):
                try:
                    frames.append(getattr(stock, prefix + name))
                except Exception:
                    frames.append(None)
            rows = statements(*frames)
        result = {"ticker": ticker, "kind": kind, "rows": rows,
                  "retrieved": datetime.now(timezone.utc).isoformat(), "source": "Yahoo Finance"}
        with _lock:
            _cache[key] = (time.monotonic() + (21600 if rows else 90), result)
            _cache.move_to_end(key)
            while len(_cache) > 160:
                _cache.popitem(last=False)
        return result
    except Exception as exc:
        raise HTTPException(503, "Company detail unavailable") from exc
    finally:
        with _lock:
            _pending.discard(key)
            _slots.release()
