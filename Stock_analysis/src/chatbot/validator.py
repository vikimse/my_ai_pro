"""Resolve names from holdings, NSE equities and NSE investment trusts."""

import csv
import io
import re
from difflib import SequenceMatcher

from ..feeds import accounts, fetch

ARCHIVE = "https://nsearchives.nseindia.com/content/equities/"
SECTORS = {
    "Banks": "Banking",
    "IT - Software": "IT services",
    "Capital Markets": "Financial services",
    "Diversified FMCG": "Consumer goods",
    "Telecom - Services": "Telecom",
}


class RequestError(Exception):
    """An expected reason to stop a portfolio request."""


def normal(name):
    text = re.sub(r"[^a-z0-9]+", " ", name.casefold().replace("&", " and ")).strip()
    text = re.sub(r"\btrst\b", "trust", text)
    return re.sub(r" (?:ltd|limited)$", "", text)


def directory(filename, key, series):
    raw = fetch(ARCHIVE + filename, key, 3600)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), skipinitialspace=True)
    result = []
    for row in reader:
        if (row.get("SERIES") or "").strip() != series:
            continue
        code = row["SYMBOL"].strip()
        name = row["NAME OF COMPANY"].strip()
        if (
            name
            and name.isprintable()
            and re.fullmatch(r"[A-Z0-9][A-Z0-9&-]{0,19}", code)
        ):
            stock = {"symbol": code, "name": name}
            if series == "IV":
                stock["series"] = series
            result.append(stock)
    if not result:
        raise ValueError("Empty listing")
    return result


def listings(target):
    # The equity file alone does not cover exchange-traded infrastructure trusts.
    trust_query = re.search(r"\btrust\b|invit|infratrust", normal(target))
    try:
        if trust_query:
            trusts = directory("INVITS_L.csv", "nse-invits.csv", "IV")
            if matches(target, trusts):
                return trusts
        equities = directory("EQUITY_L.csv", "nse-equities.csv", "EQ")
        if any(s["symbol"] == target.upper() for s in equities):
            return equities
        if not trust_query:
            try:
                trusts = directory("INVITS_L.csv", "nse-invits.csv", "IV")
            except (OSError, ValueError, KeyError, csv.Error):
                if matches(target, equities):
                    return equities
                raise
        return equities + trusts
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        raise RequestError(
            "Could not verify the NSE listings. Please try again."
        ) from exc


def aliases(stock):
    yield normal(stock["name"])
    if stock.get("query"):
        yield normal(stock["query"])
    for name in stock.get("match", "").split("|"):
        if name:
            yield normal(name)


def matches(target, stocks):
    key = normal(target)
    if not key:
        return []
    exact = [s for s in stocks if s["symbol"].casefold() == target.casefold()]
    if exact:
        return exact
    names = [(s, tuple(aliases(s))) for s in stocks]
    exact = [s for s, options in names if key in options]
    if exact:
        return exact
    prefix = [
        s for s, options in names if any(n.startswith(key + " ") for n in options)
    ]
    if prefix or len(key) < 7:
        return prefix
    # Only consider close spellings of full names. The user still has to confirm.
    return [
        s
        for s, options in names
        if any(
            abs(len(n) - len(key)) <= 2
            and n[:2] == key[:2]
            and SequenceMatcher(None, key, n).ratio() >= 0.89
            for n in options
        )
    ]


def candidates(action, target, stocks):
    held = matches(target, stocks)
    if action == "remove":
        if held:
            return held
        # A saved display name may be shorter than the official NSE name.
        # Confirm the listed name, but only for a symbol in this portfolio.
        if stocks:
            owned = {s["symbol"] for s in stocks}
            listed = [
                s for s in matches(target, listings(target)) if s["symbol"] in owned
            ]
            if listed:
                return listed
        raise RequestError(
            "I couldn’t find that stock in your portfolio. Nothing was removed."
        )
    direct = [
        s for s in held if s["symbol"] == target.upper() or normal(target) in aliases(s)
    ]
    if direct:
        return direct
    return matches(target, listings(target))


def classify(stock):
    try:
        industry = accounts(stock).get("industry")
    except Exception as exc:
        raise RequestError(
            "Could not verify the financial statements. No stock added."
        ) from exc
    if not industry:
        raise RequestError("Could not verify the sector. No stock added.")
    sector = SECTORS.get(industry, industry)
    result = dict(stock, sector=sector)
    if sector == "Banking":
        result["bank"] = True
    return result
