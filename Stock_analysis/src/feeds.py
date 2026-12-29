"""Public data adapters. All prices are in INR, with daily timestamps in IST."""

import json
import logging
import math
import re
import time
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
IST = ZoneInfo("Asia/Kolkata")


_lock = Lock()
_last = 0.0


def fetch(url, key, ttl):
    global _last
    path = ROOT / ".cache" / key
    path.parent.mkdir(exist_ok=True)
    if path.exists() and 0 <= time.time() - path.stat().st_mtime < ttl:
        return path.read_bytes()
    if key.endswith(".html"):
        with _lock:
            time.sleep(max(0, 11 - (time.monotonic() - _last)))
            _last = time.monotonic()
    request = Request(
        url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) MyStockBro/1.0"}
    )
    with urlopen(request, timeout=15) as response:
        data = response.read(12_000_000)
    if not data or b"<html" in data[:300].lower() and key.endswith((".json", ".xml")):
        raise ValueError("Unexpected response")
    path.write_bytes(data)
    return data


INDICES = {
    "NIFTY": "^NSEI",
    "Banking": "^NSEBANK",
    "IT services": "^CNXIT",
    "Beverages": "^CNXFMCG",
    "Consumer goods": "^CNXFMCG",
    "Financial services": "NIFTY_FIN_SERVICE.NS",
}


def _chart(symbol, refresh):
    code = INDICES.get(symbol, symbol + ".NS")
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + quote(code)
        + f"?period1=0&period2={int(time.time())}&interval=1d"
    )
    now = datetime.now(IST)
    ttl = 300 if 9 <= now.hour <= 16 and now.weekday() < 5 else 3600
    raw = fetch(url, symbol + ".json", 0 if refresh else ttl)
    data = json.loads(raw)["chart"]["result"][0]
    meta = data["meta"]
    if (
        meta["symbol"].upper() != code
        or meta["currency"] != "INR"
        or meta["dataGranularity"] != "1d"
    ):
        raise ValueError("Price identity, currency or interval mismatch")
    return code, data


def prices(symbol, refresh=False, series_code=None):
    code, data = _chart(symbol, refresh)
    meta = data["meta"]
    quote_meta = meta
    # InvITs can have valid history under the ordinary symbol but a stale
    # mutual-fund quote. Use the verified IV trading series for the latest bar.
    if series_code == "IV":
        _, traded = _chart(symbol + "-IV", refresh)
        quote_meta = traded["meta"]
    values = data["indicators"]["quote"][0]
    quoted = datetime.fromtimestamp(quote_meta["regularMarketTime"], IST)
    quote_day = quoted.date().isoformat()
    bars = {}
    for ts, close, high, low in zip(
        data["timestamp"], values["close"], values["high"], values["low"]
    ):
        day = datetime.fromtimestamp(ts, IST).date().isoformat()
        # The provider sometimes supplies a current quote before filling the
        # last daily close. Never apply that quote to an earlier session.
        if series_code != "IV" and day == quote_day and high and low:
            current = meta.get("regularMarketPrice")
            if current and low - 0.01 <= current <= high + 0.01:
                close = current
        if (
            close
            and math.isfinite(close)
            and close > 0
            and high
            and low
            and 0 < low <= high
            and math.isfinite(high)
        ):
            bars[day] = (
                round(close, 3),
                round(high or close, 3),
                round(low or close, 3),
            )
    if series_code == "IV":
        current = quote_meta["regularMarketPrice"]
        high, low = (
            quote_meta["regularMarketDayHigh"],
            quote_meta["regularMarketDayLow"],
        )
        if not (0 < low <= current <= high and math.isfinite(high)):
            raise ValueError("Unverified InvIT price range")
        bars[quote_day] = (current, high, low)
    series = [[day, bar[0]] for day, bar in sorted(bars.items())]
    if len(series) < 2:
        raise ValueError("Insufficient trading history")
    last, price = series[-1]
    if last != quote_day:
        raise ValueError("Daily series ends before the reported quote")
    previous = series[-2][1]
    if series_code == "IV" and len(traded["timestamp"]) == 1:
        prior = quote_meta.get("chartPreviousClose")
        if prior and abs(prior - previous) > 0.02:
            raise ValueError("InvIT history and prior close disagree")
    cutoff = (datetime.fromisoformat(last) - timedelta(weeks=52)).date().isoformat()
    return {
        "price": price,
        "quoted_at": quoted.isoformat(),
        "date": last,
        "change": round((price / previous - 1) * 100, 2),
        "high": max(b[1] for b in bars.values()),
        "low": min(b[2] for b in bars.values() if b[2] > 0),
        "year_low": min(b[2] for d, b in bars.items() if d >= cutoff and b[2] > 0),
        "year_high": max(b[1] for d, b in bars.items() if d >= cutoff),
        "series": series,
        "issuer": meta.get("longName"),
        "source": "https://finance.yahoo.com/quote/" + quote(code) + "/history/",
    }


def number(value):
    try:
        x = float(value.replace(",", "").replace("%", "").strip())
        return x if math.isfinite(x) else None
    except (ValueError, AttributeError):
        return None


def table(soup, section):
    rows = soup.select(f"#{section} table:first-of-type tr")
    cells = [[td.get_text(" ", strip=True) for td in tr.select("th,td")] for tr in rows]
    return {r[0].rstrip(" +"): r[1:] for r in cells if r}


def get(row, i=-1):
    return number(row[i]) if row and len(row) >= abs(i) else None


def prior_year(row, periods):
    latest = datetime.strptime(periods[-1][:8], "%b %Y")
    target = latest.replace(year=latest.year - 1).strftime("%b %Y")
    for label, cell in zip(periods, row or []):
        if label[:8] == target:
            return number(cell)


def growth(row, periods):
    new, old = get(row), prior_year(row, periods)
    if new is not None and old and old > 0:
        return round((new / old - 1) * 100, 1)


def peer_pe(soup):
    rows = soup.select("#peers table tr")
    if rows:
        header = [c.get_text(" ", strip=True) for c in rows[0].select("th,td")]
        for i, label in enumerate(header):
            if re.search(r"\bP/E\b|Price to Earning", label, re.IGNORECASE):
                for row in rows[1:]:
                    if "Median:" in row.get_text():
                        return get(
                            [x.get_text(" ", strip=True) for x in row.select("td,th")],
                            i,
                        )


def safe_link(url):
    return url if url and urlparse(url).scheme == "https" else None


def parse_accounts(html, symbol, url):
    soup = BeautifulSoup(html, "html.parser")
    if not any(
        unquote(a["href"].split("symbol=")[-1].split("&")[0]) == symbol
        for a in soup.select('a[href*="nseindia"][href*="symbol="]')
    ):
        raise ValueError("Cannot verify financial statement ticker")
    top = {
        li.select_one(".name").get_text(strip=True): number(
            li.select_one(".number").get_text()
        )
        for li in soup.select("#top-ratios li")
        if li.select_one(".number") and li.select_one(".name")
    }
    q, b, cf, annual, sh = [
        table(soup, s)
        for s in (
            "quarters",
            "balance-sheet",
            "cash-flow",
            "profit-loss",
            "shareholding",
        )
    ]
    equity, reserves = get(b.get("Equity Capital")), get(b.get("Reserves"))
    debt = get(b.get("Borrowings") or b.get("Borrowing"))
    de = (
        round(debt / (equity + reserves), 2)
        if equity
        and reserves is not None
        and equity + reserves > 0
        and debt is not None
        else None
    )
    sales, profit = q.get("Sales") or q.get("Revenue"), q.get("Net Profit")
    margin = q.get("OPM %")
    inc, interest = get(annual.get("Profit before tax")), get(annual.get("Interest"))
    announcements = []
    for link in soup.select("#company-announcements-tab li a[href]"):
        ts = link.select_one("time[datetime]")
        if ts and safe_link(link["href"]):
            note = link.select_one("div")
            title = (
                note.get_text(" ", strip=True).split(" - ", 1)[-1]
                if note
                else link.get_text(" ", strip=True)
            )
            announcements.append(
                {
                    "date": ts["datetime"][:10],
                    "title": title,
                    "url": link["href"],
                    "source": "BSE",
                }
            )
    industry = soup.select_one('#peers a[href^="/market/"]')
    return {
        "source": url,
        "industry": industry.get_text(" ", strip=True) if industry else None,
        "quarter": q[""][-1][:8],
        "sales": growth(sales, q[""]),
        "profit": growth(profit, q[""]),
        "earnings": get(profit),
        "margin": get(margin),
        "old_margin": prior_year(margin, q[""]),
        "roe": top.get("ROE"),
        "roce": top.get("ROCE"),
        "peer": peer_pe(soup),
        "pe": top.get("Stock P/E"),
        "book": top.get("Book Value"),
        "spot": top.get("Current Price"),
        "debt": de,
        "operating_cash": get(cf.get("Cash from Operating Activity")),
        "coverage": round(1 + inc / interest, 1)
        if inc is not None and interest
        else None,
        "npa": get(q.get("Net NPA %")),
        "promoters": get(sh.get("Promoters")),
        "annual_eps": dict(
            zip(annual.get("", []), map(number, annual.get("EPS in Rs", [])))
        ),
        "filings": announcements,
    }


def accounts(stock):
    symbol = stock["symbol"]
    for basis in [""] if stock.get("bank") else ["consolidated/", ""]:
        url = f"https://www.screener.in/company/{symbol}/{basis}"
        try:
            return parse_accounts(
                fetch(url, symbol + ("-group" if basis else "") + ".html", 3600),
                symbol,
                url,
            )
        except HTTPError as exc:
            if not basis or exc.code != 404:
                raise
        except URLError:
            raise
        except Exception:
            if not basis:
                raise
            logging.getLogger(__name__).warning(
                "%s consolidated data unavailable, trying standalone",
                symbol,
                exc_info=True,
            )


def news(stock, days):
    target = stock.get("query", stock["name"])
    params = urlencode(
        {"q": f"{target} when:{days}d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
    )
    url = "https://news.google.com/rss/search?" + params
    feed = ElementTree.fromstring(fetch(url, f"{stock['symbol']}-{days}.xml", 900))
    if feed.find("channel") is None:
        raise ValueError("Missing RSS channel")
    items = []
    for item in feed.findall("./channel/item"):
        link = safe_link(item.findtext("link"))
        title = item.findtext("title", "").rsplit(" - ", 1)[0]
        if link and item.findtext("pubDate") and title:
            dt = parsedate_to_datetime(item.findtext("pubDate")).astimezone(IST)
            items.append(
                {
                    "title": title,
                    "date": dt.date().isoformat(),
                    "source": item.findtext("source") or "Google News",
                    "url": link,
                }
            )
    return items
