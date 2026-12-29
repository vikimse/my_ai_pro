"""Build a dashboard data file without personal position fields."""

import json

from .main import HTML, LATEST, analyse, encode, write

PUBLIC_FIELDS = {
    "symbol",
    "name",
    "sector",
    "bank",
    "quote",
    "financials",
    "status",
    "reason",
    "tags",
    "gaps",
    "warnings",
    "news",
    "update",
    "articles",
    "historical_pe",
    "valuation",
    "movement",
    "previous",
}


def public_report(report):
    stocks = report["stocks"]
    if (
        not report.get("market")
        or not stocks
        or not any(s["status"] != "Unavailable" for s in stocks)
    ):
        raise ValueError("No usable market report. Retain the last published data.")
    return {
        "generated": report["generated"],
        "stamp": report["stamp"],
        "market": report["market"],
        "news_days": report["news_days"],
        "stocks": [
            {name: value for name, value in stock.items() if name in PUBLIC_FIELDS}
            for stock in stocks
        ],
    }


if __name__ == "__main__":
    analyse()
    snapshot = public_report(json.loads(LATEST.read_text()))
    write(HTML.parent / "latest.json", encode(snapshot))
