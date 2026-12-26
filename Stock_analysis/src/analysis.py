"""Deterministic portfolio screens. Percentages are in percentage points."""

import calendar
import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from statistics import median
from urllib.request import Request, urlopen

from .feeds import ROOT

RISK = re.compile(
    r"\b(fraud|scam|probe|default(?:s|ed)?|insolvency|penalt(?:y|ies)|fined|raids?|downgraded by (?:crisil|icra)|cuts? guidance|profit (?:slumps|drops|plunges|falls)|order cancel\w*|profit warning|regulatory action|show.cause notice|resignation of (?:the )?(?:ceo|cfo|auditor))\b",
    re.IGNORECASE,
)
EVENT = re.compile(
    r"\b(acquir\w+|acquisition|divest\w*|merger|stake sale|RCB sale|completes? .{0,20}sale|pulls out|terminat\w+|guides|raises guidance|demerger|buyback|rights issue|(?:wins?|bags?|secures?|receives?|awarded|signed) .{0,65}(?:orders?|contract|deal)|profit (?:soars|rises|jumps)|revenue (?:falls|surges)|appoints .{0,30}(?:ceo|cfo)|capital raise|fundrais\w*)\b",
    re.IGNORECASE,
)
NOISE = re.compile(
    r"\b(target price|price target|stock picks?|stocks? to buy|preview|rumou?rs?|trading window|board meeting|intimation|share price today|may acquire|could acquire|expected to|denies)\b",
    re.IGNORECASE,
)


def model_selection(items):
    """Optional local model can select existing headlines only, never issue a rating."""
    model = os.getenv("MYSTOCKBRO_MODEL")
    if not model or not items:
        return items[:2]
    try:
        prompt = (ROOT / "prompts/news_analysis.md").read_text()
        payload = {
            "model": model,
            "stream": False,
            "format": "json",
            "prompt": prompt
            + json.dumps([x["title"] for x in items], ensure_ascii=False),
            "options": {"temperature": 0},
        }
        req = Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=25) as response:
            indexes = json.loads(json.load(response)["response"])["indexes"]
        selected = [
            items[i]
            for i in dict.fromkeys(indexes)
            if type(i) is int and 0 <= i < len(items)
        ]
        return selected[:2] or items[:2]
    except Exception:
        logging.getLogger(__name__).warning(
            "Local model unavailable, using rule filter", exc_info=True
        )
        return items[:2]


def material(stock, stories, filings, today, days):
    candidates = []
    seen = set()
    tokens = stock.get("match") or stock["name"].split()[0]
    for item in filings + stories:
        if (
            not (today - timedelta(days=days)).isoformat()
            <= item["date"]
            <= today.isoformat()
        ):
            continue
        title = item["title"]
        if re.search(
            r"penalty.*(?:lakh|thousand)|(?:lakh|thousand) penalty|order from |on ITC dispute|ITC (?:claim|denial|reversal)|GST .{0,30}ITC",
            title,
            re.IGNORECASE,
        ):
            continue
        if item["source"] != "BSE" and not re.search(
            r"\b(?:" + tokens + r")\b", title, re.IGNORECASE
        ):
            continue
        if stock["symbol"] == "ITC" and re.search(
            r"ITC Hotels|input tax|\bGST|ITC and refunds", title, re.IGNORECASE
        ):
            continue
        if stock["symbol"] == "IRCTC" and re.search(
            r"(?:IRCTC (?:hotel )?scam|IRCTC case).*(?:Yadav|Rabri|Lalu)|(?:Yadav|Rabri|Lalu).*IRCTC",
            title,
            re.IGNORECASE,
        ):
            continue
        if NOISE.search(title) or (
            item["source"] != "BSE"
            and re.search(r"advises on|\bvs\b", title, re.IGNORECASE)
        ):
            continue
        hit = RISK.search(title) or EVENT.search(title)
        if not hit:
            continue
        key = hit.group().lower().split()[0][:4]
        if key.startswith("acqu"):
            key = "acquire"
        if re.search(r"\b(orders?|contract)\b", hit.group(), re.IGNORECASE):
            key = "contract"
        if key in seen:
            continue
        seen.add(key)
        candidates.append(dict(item, risk=bool(RISK.search(title))))
    candidates.sort(
        key=lambda i: (i["risk"], i["source"] == "BSE", i["date"]), reverse=True
    )
    # A flagged risk must remain visible even if the optional model omits it.
    if candidates and candidates[0]["risk"]:
        return candidates[:2]
    return model_selection(candidates[:10])


def month_end(label):
    dt = datetime.strptime(label, "%b %Y").date()
    return dt.replace(day=calendar.monthrange(dt.year, dt.month)[1])


def historical_pe(series, eps):
    # Approximate fiscal year-end multiples using the last traded close and FY EPS.
    samples = []
    for label, value in [(k, v) for k, v in eps.items() if k != "TTM"][-5:]:
        if value and value > 0:
            end = month_end(label[:8])
            start = (end - timedelta(days=10)).isoformat()
            price = next(
                (p for d, p in reversed(series) if start <= d <= end.isoformat()), None
            )
            if price:
                samples.append(price / value)
    return round(median(samples), 1) if len(samples) >= 3 else None


def expected_session(now, holidays):
    day = now.date()
    if (now.hour, now.minute) < (9, 30):
        day -= timedelta(days=1)
    while day.weekday() >= 5 or day in holidays:
        day -= timedelta(days=1)
    return day


def movement(p, market, sector, alerts, warnings):
    if not p or p["change"] >= 0:
        return ""
    comparisons = []
    for label, ref in [("Nifty 50", market), ("Sector index", sector)]:
        if ref and ref["date"] == p["date"]:
            comparisons.append(f"{label} {ref['change']:+.2f}%")
    context = ", ".join(comparisons) + ". " if comparisons else ""
    if warnings and not alerts:
        context += "Financial concerns warrant a closer look. "
    if alerts:
        context += "See recent events below. "
    if market and market["date"] == p["date"] and market["change"] < 0:
        if p["change"] < market["change"] - 1:
            context += "Fell more than the broad index. "
        else:
            context += "Moved lower with the broad market. "
    return context + "No confirmed cause for the move."


def assess(stock, p, f, stories, market, sector, now, rules):
    today = now.date()
    alerts = material(
        stock, stories or [], f.get("filings", []), today, rules["news_days"]
    )
    gaps, warnings = [], []
    if not p:
        gaps.append("Price unavailable")
    else:
        session = date.fromisoformat(p["date"])
        if (
            session < expected_session(now, rules["holidays"])
            or session > today
            or (today - session).days > rules["max_quote_age_days"]
            or market
            and p["date"] < market["date"]
        ):
            gaps.append("Stale or mismatched quote")
        p["from_high"] = round((p["price"] / p["high"] - 1) * 100, 2)
        p["from_low"] = round((p["price"] / p["low"] - 1) * 100, 2)
        p["from_year_low"] = round((p["price"] / p["year_low"] - 1) * 100, 2)
    if not stories or not any(
        (today - timedelta(days=rules["news_days"])).isoformat()
        <= article["date"]
        <= today.isoformat()
        for article in stories
    ):
        gaps.append("News unavailable")
    if not f:
        gaps.append("Results unavailable")
    elif (
        not 0 <= (today - month_end(f["quarter"])).days <= rules["max_quarter_age_days"]
    ):
        gaps.append("Stale quarterly results")
    if f and p and f.get("spot") and abs(f["spot"] / p["price"] - 1) > 0.06:
        gaps.append("Price sources disagree")
    if f and any(
        f.get(x) is None for x in ("profit", "sales", "earnings", "roe", "pe")
    ):
        gaps.append("Incomplete financials")
    if f and stock.get("bank"):
        if f.get("npa") is None:
            gaps.append("Asset quality unavailable")
        elif f["npa"] > rules["max_net_npa"]:
            warnings.append("Elevated net NPA")
    elif f:
        if f.get("debt") is None or f.get("operating_cash") is None:
            gaps.append("Balance sheet or cash flow incomplete")
        if (f.get("debt") or 0) > rules["max_debt_equity"]:
            warnings.append("High debt relative to equity")
        if f.get("operating_cash") is not None and f["operating_cash"] < 0:
            warnings.append("Negative operating cash flow")
        if f.get("coverage") is not None and f["coverage"] < 2:
            warnings.append("Thin interest coverage")
        if (
            f.get("margin") is not None
            and f.get("old_margin") is not None
            and f["old_margin"] - f["margin"] >= 5
        ):
            warnings.append("Operating margin fell at least 5 points")
    if (f.get("profit") or 0) <= -rules["profit_decline"]:
        warnings.append(f"Profit down {abs(f['profit']):g}% YoY")
    if (f.get("sales") or 0) <= -rules["revenue_decline"]:
        warnings.append(f"Revenue down {abs(f['sales']):g}% YoY")
    if f.get("earnings") is not None and f["earnings"] <= 0:
        warnings.append("No quarterly profit")
    if any(a["risk"] for a in alerts):
        warnings.append("Check flagged news before acting")

    hist = historical_pe(p["series"], f.get("annual_eps", {})) if p and f else None
    pe = f.get("pe")
    benchmarks = [v for v in (hist, f.get("peer")) if v and v > 0]
    valuation = "Insufficient history"
    if pe and pe > 0 and benchmarks:
        if pe >= min(benchmarks) * (1 + rules["pe_premium"] / 100):
            valuation = "Premium"
        elif len(benchmarks) == 2 and pe <= min(benchmarks) * (
            1 - rules["pe_discount"] / 100
        ):
            valuation = "Discount"
        else:
            valuation = "No clear discount"
    if (
        hist is None
        and f.get("peer")
        and pe
        and pe < f["peer"]
        and valuation != "Premium"
    ):
        valuation = "Below peers, limited history"
    tags = []
    if p:
        if p["from_high"] >= -rules["near_high"]:
            tags.append("Near record high")
        if p["from_low"] <= rules["near_low"]:
            tags.append("Near record low")
        if p["from_year_low"] <= rules["near_year_low"]:
            tags.append("Near 52-week low")
        if p["from_high"] <= -rules["drawdown"]:
            tags.append("Large drawdown")
        if p["change"] <= -rules["daily_fall"]:
            tags.append("Sharp daily fall")
    if gaps:
        status, reason = "Unavailable", " · ".join(gaps)
    elif "Near record high" in tags:
        status, reason = "Avoid buying", "Within the record-high exclusion zone"
    elif warnings:
        status, reason = "Review", warnings[0]
    elif valuation == "Premium":
        status, reason = "Avoid buying", "P/E above a comparison threshold"
    elif "Sharp daily fall" in tags:
        status, reason = "Review", "Sharp decline requires investigation"
    elif (
        valuation == "Discount"
        and f["profit"] > 0
        and f["sales"] > 0
        and f["roe"] >= rules["min_roe"]
        and not alerts
    ):
        status, reason = "Invest", "P/E below both benchmarks with positive growth"
    elif tags or valuation == "Discount":
        signal = tags[0] if tags else "P/E discount"
        if f["profit"] <= 0:
            signal += ", profit growth is weak"
        elif valuation != "Discount":
            signal += ", valuation unconfirmed"
        status, reason = "Get ready", signal + ". Wait before buying"
    else:
        status, reason = "Hold", "No clear buying signal"
    update = alerts[0]["title"] if alerts else (gaps or warnings or ["All normal"])[0]
    row = dict(
        stock,
        quote=p,
        financials={k: v for k, v in f.items() if k not in ("filings", "annual_eps")},
        status=status,
        reason=reason,
        tags=tags,
        gaps=gaps,
        warnings=warnings,
        news=alerts,
        update=update,
        articles=len(stories or []),
        historical_pe=hist,
        valuation=valuation,
        movement=movement(p, market, sector, alerts, warnings),
    )
    if p and stock.get("quantity") and stock.get("cost"):
        row["value"] = round(stock["quantity"] * p["price"], 2)
        row["gain"] = round(stock["quantity"] * (p["price"] - stock["cost"]), 2)
    return row
