"""Answer portfolio questions with read-only local checks and GitHub GETs."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.request import urlopen

import yaml
from bs4 import BeautifulSoup

from .. import main
from . import repository as repo
from .validator import RequestError, matches, normal

HELP = (
    "I can add or remove one stock after you confirm. Try “Add Company A”, "
    "“Remove Company B”, “Show my stocks” or “Is my dashboard updated?”"
)
ERRORS = (
    RequestError,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    yaml.YAMLError,
)


def intent(text):
    q = " ".join(text.casefold().replace("’", "'").split()).strip(" .!?")
    q = re.sub(r"^(?:please |(?:can|could|would) you (?:please )?)", "", q)
    if q in {"hi", "hello", "hey", "good morning", "good evening", "good afternoon"}:
        return "hello"
    if q in {"thanks", "thank you", "thanks a lot", "ok thanks", "thank you so much"}:
        return "thanks"
    if q in {
        "help",
        "what can you do",
        "how do i use this",
        "how does this work",
        "commands",
    }:
        return "help"
    if re.fullmatch(
        r"(?:show|list|show me|what are|which are|what's in|what is in)?\s*(?:my |the )?(?:stocks|holdings|portfolio|stock list)(?: in my (?:portfolio|dashboard))?",
        q,
    ) or q in {"which stocks do i have", "what stocks do i have"}:
        return "list"
    if re.search(r"\bhow many (?:stocks|holdings)|\b(?:stock|holdings?) count\b", q):
        return "count"
    if re.match(
        r"^(add|remove|include|delete|refresh|update|push|run|buy|sell|modify|change|execute|analyse|analyze)\b",
        q,
    ):
        return None
    if re.search(
        r"\b(?:still|status|delay|delayed|in progress|what is happening|what’s going on|what is going on|what's going on|what's happening|what happened|taking so long|finished|done|last refresh\w*|last updated|was it successful|did it work|how long|why hasn't|not showing|not visible|missing|not removed|not added|can'?t see|cannot see|check again|any updates?|any progress|completed|taking so long)\b",
        q,
    ):
        return "status"
    if re.match(
        r"^(?:is|are|was|were|has|have|did|do|when|why|where|check|verify|i |it |you )\b",
        q,
    ) and re.search(
        r"\b(?:dashboard|stock|portfolio|holdings|push\w*|publish\w*|added|removed|add|remove|workflow|refresh\w*|updated|showing|visible|there|gone|already|see|succeed\w*)\b",
        q,
    ):
        return "status"
    return None


def symbols(rows):
    if not isinstance(rows, list):
        raise TypeError("Invalid stock list")
    codes = [row["symbol"] for row in rows]
    if len(set(codes)) != len(codes):
        raise ValueError("Duplicate stock")
    return codes


def recent(stocks):
    """Recover recent names and the last change across app restarts from local Git."""
    known = {s["symbol"]: s for s in stocks}
    previous = None
    try:
        path = "Stock_analysis/config/portfolio.yaml"
        revisions = repo.git(
            main.ROOT, "log", "-5", "--format=%H", "--", "config/portfolio.yaml"
        ).splitlines()
        for rev in revisions:
            rows = yaml.safe_load(repo.git(main.ROOT, "show", rev + ":" + path))
            for row in rows:
                known.setdefault(row["symbol"], row)
            if previous is None:
                changes = set(symbols(rows)) ^ set(symbols(stocks))
                if len(changes) == 1:
                    previous = known[changes.pop()]
    except ERRORS:
        pass
    return list(known.values()), previous


def mentioned(text, known):
    # Prefer the longest matching name. Never use a partial match to edit a file.
    words = normal(text).split()[:40]
    for size in range(min(10, len(words)), 0, -1):
        found = {}
        for i in range(len(words) - size + 1):
            fragment = " ".join(words[i : i + size])
            if fragment in {
                "the",
                "my",
                "it",
                "is",
                "a",
                "in",
                "on",
                "i",
                "me",
                "do",
                "you",
                "to",
                "and",
                "of",
                "yes",
                "no",
                "can",
                "are",
                "for",
                "stock",
                "dashboard",
                "portfolio",
                "still",
                "how",
                "what",
                "why",
                "was",
                "has",
                "there",
                "see",
                "status",
                "show",
                "check",
                "update",
            }:
                continue
            for stock in matches(fragment, known):
                found[stock["symbol"]] = stock
        if found:
            return list(found.values())
    return []


def local_report():
    doc = BeautifulSoup((main.ROOT / "output/index.html").read_bytes(), "html.parser")
    return symbols(json.loads(doc.select_one("#snapshot").string)["stocks"])


def remote_portfolio(slug):
    head = repo.read_json(f"https://api.github.com/repos/{slug}/commits/main")["sha"]
    if not re.fullmatch("[a-f0-9]{40}", head):
        raise ValueError("Invalid revision")
    with urlopen(
        f"https://raw.githubusercontent.com/{slug}/{head}/Stock_analysis/config/portfolio.yaml",
        timeout=10,
    ) as res:
        return head, yaml.safe_load(res.read())


def safely(fn, *args):
    try:
        return fn(*args)
    except ERRORS:
        return None


def label(stock):
    return f"{stock['name']} ({stock['symbol']})"


def diagnose(text, stocks, context=None):
    local = symbols(stocks)
    slug = safely(repo.github_slug, main.ROOT)
    if not slug:
        return (
            "I couldn't verify the GitHub repository. No changes were made.",
            {},
            context,
        )
    links = {
        "dashboard": repo.dashboard_url(slug),
        "workflow": f"https://github.com/{slug}/actions/workflows/stock-refresh.yml",
    }
    with ThreadPoolExecutor(max_workers=4) as pool:
        remote = pool.submit(safely, remote_portfolio, slug)
        run = pool.submit(safely, repo.workflow_run, slug)
        public = pool.submit(safely, repo.published, slug)
        saved = pool.submit(safely, local_report)
        known, previous = recent(stocks)
        head = safely(repo.git, main.ROOT, "rev-parse", "HEAD")
        remote, run, public, saved = [
            job.result() for job in (remote, run, public, saved)
        ]
    remote_codes = safely(symbols, remote[1]) if remote else None
    public_codes = safely(symbols, public["stocks"]) if public else None
    universe = {s["symbol"]: s for s in known}
    for rows in [
        remote[1] if remote_codes is not None else [],
        public["stocks"] if public_codes is not None else [],
        [context] if context else [],
    ]:
        for row in rows:
            if row.get("name"):
                universe.setdefault(row["symbol"], row)
    found = mentioned(text, list(universe.values()))
    if len(found) > 1:
        return (
            "Which stock do you mean? Ask again with its symbol. "
            + ", ".join(s["symbol"] for s in found),
            {},
            context,
        )
    followup = re.search(
        r"\b(it|that|this|again|last|done|happening|push|delay|there|removed|added)\b",
        text,
        re.IGNORECASE,
    )
    target = found[0] if found else ((context or previous) if followup else None)
    lines = []
    if (
        not found
        and re.search(
            r"\b(see|showing|visible|missing|already added|was .+ removed|in my portfolio)\b",
            text,
            re.IGNORECASE,
        )
        and not re.search(r"\b(it|that|this)\b", text, re.IGNORECASE)
    ):
        target = None
        lines.append(
            "I couldn't identify that holding in recent records. Try its NSE symbol."
        )
    if target:
        code = target["symbol"]
        where = []
        for name, codes in [
            ("local portfolio", local),
            ("local dashboard", saved),
            ("GitHub", remote_codes),
            ("published report", public_codes),
        ]:
            state = (
                "unknown" if codes is None else "present" if code in codes else "absent"
            )
            where.append(f"{name} — {state}")
        lines.append(label(target) + "\n" + "\n".join(where))
    if saved is None:
        lines.append("I couldn't read the local dashboard.")
    elif saved != local:
        lines.append("The saved local dashboard differs from your portfolio.")
    if target and public_codes is not None and remote_codes is not None:
        name = target["name"]
        if code not in local and code not in remote_codes and code not in public_codes:
            lines.insert(
                0,
                f"I checked {name}. It’s absent from the portfolio and the published dashboard.",
            )
        elif code not in local and code in public_codes:
            lines.insert(
                0,
                f"{name} is absent locally but still appears in the published report.",
            )
        elif code in local and code in public_codes:
            lines.insert(
                0, f"{name} is still in both your portfolio and the published report."
            )
        else:
            lines.insert(0, f"The saved and published records for {name} differ.")
    if remote_codes is None:
        lines.append("I couldn't verify the GitHub portfolio or push.")
    elif remote_codes != local:
        lines.append(
            "Your local portfolio and GitHub differ. Check git status and the last push before retrying."
        )
    elif head and head == remote[0]:
        lines.append(
            f"GitHub has commit {head[:7]} and matches your {len(local)} local holdings."
        )
    else:
        lines.append(
            "The holdings match GitHub, but I couldn't verify your latest local commit on main."
        )
    if public_codes is not None:
        stamp = (
            datetime.fromisoformat(public["generated"])
            .astimezone()
            .strftime("%d %b %Y at %H:%M %Z")
        )
        lines.append(f"Published report · {len(public_codes)} holdings · {stamp}.")
    else:
        lines.append("I couldn't verify the published report.")
    if run and run.get("html_url"):
        links["workflow"] = run["html_url"]
    if not run:
        lines.append(
            "I couldn't verify the workflow status. Check the latest analysis run."
        )
    elif run.get("status") != "completed":
        lines.append(
            "The dashboard refresh is in progress. It may take a few minutes. The open page checks every 30 seconds."
        )
    elif run.get("conclusion") != "success":
        lines.append(
            f"The latest workflow ended with {run.get('conclusion')}. Check the workflow before retrying."
        )
    elif (
        public_codes is not None
        and (
            public_codes != remote_codes
            or public.get("source_sha") != run.get("head_sha")
        )
        and remote_codes is not None
    ):
        lines.append(
            "The published report doesn't match the latest GitHub update yet. Check again in a few minutes."
        )
    elif (
        public_codes == remote_codes == local
        and public is not None
        and public.get("source_sha") == run.get("head_sha")
    ):
        lines.append(
            "The published dashboard is up to date. If your tab still looks different, click Refresh or reopen the dashboard."
        )
    return "\n\n".join(lines), links, target or context
