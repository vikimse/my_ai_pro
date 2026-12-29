import argparse
import json
import logging
import os
import re
import sys
import tempfile
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import yaml

from .analysis import assess
from .feeds import INDICES, IST, ROOT, accounts, news, prices

INPUT = ROOT / "input"
LATEST = INPUT / "latest_analysis.json"
HTML = ROOT / "output/index.html"


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(content)
    os.replace(tmp.name, path)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def render(report):
    template = (ROOT / "src/dashboard.html").read_text()
    return template.replace("__REPORT__", encode(report).replace("<", "\\u003c"))


def markdown(report):
    lines = [
        "# MyStock Dashboard",
        "",
        report["stamp"],
        "",
        "Rule-based screen for research. Quotes may be delayed.",
        "",
    ]
    for r in report["stocks"]:
        p = r["quote"]
        lines += [f"## {r['name']} · {r['status']}", ""]
        if p:
            lines.append(
                f"[₹{p['price']:,.2f} ({p['change']:+.2f}%)]({p['source']}) · {p['date']} · "
                f"{p['from_high']:+.1f}% from high · {p['from_low']:+.1f}% from low"
            )
        lines += ["", r["reason"] + ". " + r["movement"], ""]
        if r["tags"] or r["warnings"] or r["gaps"]:
            lines += [" · ".join(r["tags"] + r["warnings"] + r["gaps"]), ""]
        f = r["financials"]
        if f:
            lines.append(
                f"[{f['quarter']} results]({f['source']}) · Sales YoY {f.get('sales')}% · "
                f"Profit YoY {f.get('profit')}% · P/E {f.get('pe')} · {r['valuation']}"
            )
        lines += [f"- [{x['title']}]({x['url']})" for x in r["news"]] or [r["update"]]
        lines.append("")
    return (
        "\n".join(lines)
        .replace("None%", "unavailable")
        .replace("P/E None", "P/E unavailable")
    )


def get(fn, key, *args):
    try:
        return fn(*args)
    except Exception as error:
        logging.getLogger(__name__).exception("%s %s", key, fn.__name__)
        print(f"{key} · {fn.__name__} unavailable ({error})", file=sys.stderr)
        return None


def analyse(refresh_quotes=False):
    stocks = yaml.safe_load((ROOT / "config/portfolio.yaml").read_text())
    save_report(build_report(stocks, refresh_quotes, progress=print))


def build_report(stocks, refresh_quotes=False, progress=None):
    """Analyse a candidate list without modifying the portfolio or reports."""
    rules = yaml.safe_load((ROOT / "config/rules.yaml").read_text())
    symbols = [s["symbol"] for s in stocks]
    if len(set(symbols)) != len(symbols) or not all(
        re.fullmatch(r"[A-Z0-9&-]+", s) for s in symbols
    ):
        raise ValueError("Use unique uppercase NSE symbols")
    prev = json.loads(LATEST.read_text()) if LATEST.exists() else {}
    previous = {s["symbol"]: s["status"] for s in prev.get("stocks", [])}
    if progress:
        progress(
            f"Checking {len(stocks)} holdings. Fresh statement downloads are paced to respect provider limits."
        )
    with ThreadPoolExecutor(max_workers=5) as pool:
        indices = {s: pool.submit(get, prices, s, s, refresh_quotes) for s in INDICES}
        quotes = {
            s["symbol"]: pool.submit(
                get, prices, s["symbol"], s["symbol"], refresh_quotes, s.get("series")
            )
            for s in stocks
        }
        stories = {
            s["symbol"]: pool.submit(get, news, s["symbol"], s, rules["news_days"])
            for s in stocks
        }
        statements = {
            s["symbol"]: pool.submit(get, accounts, s["symbol"], s) for s in stocks
        }
    now = datetime.now(IST)
    market = indices["NIFTY"].result()
    rows = []
    for s in stocks:
        k = s["symbol"]
        sector = indices[s["sector"]].result() if s["sector"] in indices else None
        r = assess(
            s,
            quotes[k].result(),
            statements[k].result() or {},
            stories[k].result(),
            market,
            sector,
            now,
            rules,
        )
        r["previous"] = previous.get(k)
        rows.append(r)
        if progress:
            progress(f"{k:14s} {r['status']:14s} {r['reason']}")
    if (
        prev
        and stocks
        and (
            not any(r["quote"] for r in rows)
            or all(r["status"] == "Unavailable" for r in rows)
        )
    ):
        raise RuntimeError("No usable refresh. Keeping the previous report.")
    return {
        "stamp": now.strftime("%d %b %Y · %H:%M IST"),
        "generated": now.isoformat(),
        "stocks": rows,
        "market": market,
        "news_days": rules["news_days"],
    }


def save_report(report):
    now = datetime.fromisoformat(report["generated"])
    rows, market = report["stocks"], report["market"]
    page, summary, data = render(report), markdown(report), encode(report)
    history = dict(
        report,
        stocks=[
            dict(
                r,
                quote={k: v for k, v in (r["quote"] or {}).items() if k != "series"}
                or None,
            )
            for r in rows
        ],
        market={k: v for k, v in (market or {}).items() if k != "series"},
    )
    write(
        INPUT / "history" / (now.strftime("%Y-%m-%d_%H%M%S_%f") + ".json"),
        encode(history),
    )
    write(INPUT / "latest_report.md", summary)
    write(LATEST, data)
    write(HTML, page)
    logging.getLogger(__name__).info("Saved report with %s rows", len(rows))


def main():
    parser = argparse.ArgumentParser(
        description="Analyse the configured NSE portfolio or rebuild the HTML from the latest report."
    )
    parser.add_argument(
        "prompt",
        nargs="*",
        help="Use 'chat' for the portfolio assistant, or enter a portfolio analysis prompt.",
    )
    parser.add_argument(
        "--no-open", action="store_true", help="Do not launch a browser"
    )
    parser.add_argument(
        "--offline", action="store_true", help="Rebuild the page from saved data"
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve the local dashboard with on-demand refresh",
    )
    args = parser.parse_args()
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        filename=ROOT / "logs/mystockbro.log",
        level=logging.INFO,
        format="%(asctime)s %(message)s",
    )
    if args.prompt and args.prompt[0].casefold() == "chat":
        if len(args.prompt) != 1 or args.serve or args.offline:
            parser.error(
                "Run mystockbro chat, then enter one add or remove request at a time."
            )
        from .chatbot.chat import run

        return run()
    prompt = " ".join(args.prompt).lower().strip(" .“”")
    offline = args.offline or prompt in (
        "refresh the html",
        "refresh html",
        "open dashboard",
    )
    if (
        prompt
        and not offline
        and not re.search(r"\b(analyse|analyze|generate|update|run)\b", prompt)
    ):
        parser.error('Use "analyse the stocks listed" or "refresh the html"')
    try:
        if args.serve:
            from .server import serve

            serve(open_browser=not args.no_open)
            return 0
        if offline:
            write(HTML, render(json.loads(LATEST.read_text())))
        else:
            analyse()
        print(HTML.as_uri())
        if not args.no_open:
            webbrowser.open(HTML.as_uri())
        return 0
    except Exception as e:
        logging.getLogger(__name__).exception("Refresh failed")
        print(f"Refresh failed: {e}", file=sys.stderr)
        return 1
