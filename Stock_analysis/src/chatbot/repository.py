"""Restrict publishing to one tracked portfolio file on the current main branch."""

import json
import os
import re
import subprocess
import time
from datetime import datetime
from urllib.request import Request, urlopen

from .validator import RequestError


def git(root, *args):
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise RequestError(
            f"Git {args[0]} failed. Check repository access and your connection."
        ) from exc


def github_slug(root):
    remote = git(root, "remote", "get-url", "--push", "--all", "origin")
    if remote != git(root, "remote", "get-url", "origin"):
        raise RequestError("The fetch and push destinations differ. Check origin.")
    match = re.fullmatch(
        r"(?:git@github\.com:|https://github\.com/|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?",
        remote,
    )
    if not match:
        raise RequestError("Expected a single GitHub origin. No changes made.")
    return match[1]


def preflight(root):
    if git(root, "branch", "--show-current") != "main":
        raise RequestError("Switch to main before changing the portfolio.")
    git(root, "ls-files", "--error-unmatch", "--", "config/portfolio.yaml")
    if git(root, "status", "--porcelain", "--", "config/portfolio.yaml"):
        raise RequestError(
            "The portfolio has uncommitted changes. Save or resolve them first."
        )
    slug = github_slug(root)
    base = git(root, "rev-parse", "HEAD")
    remote = git(root, "ls-remote", "--exit-code", "origin", "refs/heads/main")
    if remote.split()[0] != base:
        raise RequestError(
            "Local and remote main differ. Synchronise them before changing the portfolio."
        )
    return slug, base


def commit_portfolio(root, symbol, base, action):
    git(
        root,
        "commit",
        "--only",
        "-m",
        f"Add {symbol} to stock portfolio"
        if action == "add"
        else f"Remove {symbol} from stock portfolio",
        "--",
        "config/portfolio.yaml",
    )
    commit = git(root, "rev-parse", "HEAD")
    path = git(root, "ls-files", "--full-name", "--", "config/portfolio.yaml")
    changed = git(root, "diff", "--no-relative", "--name-only", base, commit)
    if git(root, "rev-parse", "HEAD^") != base or changed != path:
        raise RequestError(
            "Unexpected commit contents. Push stopped. Check git status."
        )
    return commit


def push(root, commit):
    try:
        git(
            root,
            "-c",
            "push.followTags=false",
            "push",
            "origin",
            f"{commit}:refs/heads/main",
        )
    except RequestError as exc:
        raise RequestError(
            f"Local commit {commit[:7]} saved. Push not confirmed. Check git status and retry "
            "'git push origin main' after resolving any connection or branch issue."
        ) from exc


def read_json(url):
    req = Request(
        url, headers={"User-Agent": "MyStockBro", "Cache-Control": "no-cache"}
    )
    with urlopen(req, timeout=10) as res:
        return json.load(res)


def dashboard_url(slug):
    owner, repo = slug.split("/")
    return f"https://{owner}.github.io/{repo}/Stock_analysis/dashboard/"


def workflow_run(slug, commit=None):
    query = f"head_sha={commit}" if commit else "branch=main"
    endpoint = f"https://api.github.com/repos/{slug}/actions/workflows/stock-refresh.yml/runs?{query}&per_page=1"
    runs = read_json(endpoint)["workflow_runs"]
    return runs[0] if runs else None


def published(slug):
    url = f"https://raw.githubusercontent.com/{slug}/stock-data/latest.json"
    report = read_json(f"{url}?_refresh={time.time_ns()}")
    stamp = datetime.fromisoformat(report["generated"])
    rows = report["stocks"]
    if (
        not isinstance(rows, list)
        or stamp.tzinfo is None
        or not report["market"]["series"]
        or not report.get("source_sha")
        or any(not r["symbol"] or not r["status"] for r in rows)
    ):
        raise ValueError("Incomplete published report")
    return report


def publication(slug, commit, symbol, *, action, expected, operation, timeout=360):
    """Require the report for this push and the entire expected symbol list."""
    end = time.monotonic() + timeout
    complete = False
    operation.workflow = (
        f"https://github.com/{slug}/actions/workflows/stock-refresh.yml"
    )
    operation.update(5, "Push confirmed. Waiting for GitHub Actions.")
    issue = "The workflow is still pending or its status is unavailable."
    while True:
        try:
            if not complete:
                run = workflow_run(slug, commit)
                if run and run["head_sha"] == commit:
                    operation.workflow = run["html_url"]
                    if run["status"] == "completed":
                        if run["conclusion"] != "success":
                            raise RequestError(
                                f"Portfolio pushed. Dashboard workflow ended with {run['conclusion']}. Check the workflow before retrying."
                            )
                        complete = True
                        operation.update(
                            6, "Checking the report version and every holding."
                        )
                    else:
                        issue = "GitHub is refreshing the dashboard. This can take a few minutes."
                        operation.update(5, issue)
            if complete:
                report = published(slug)
                rows = report["stocks"]
                actual = [s["symbol"] for s in rows]
                issue = "The published report is still from another commit or its holdings differ."
                if (
                    report["source_sha"] == commit
                    and actual == expected
                    and (symbol in actual) == (action == "add")
                ):
                    operation.dashboard = dashboard_url(slug)
                    operation.update(
                        7, f"Verified {len(actual)} published holdings.", "done"
                    )
                    verb = "Added" if action == "add" else "Removed"
                    message = f"{verb} {operation.proposal.stock['name']} ({symbol}). The published dashboard now has {len(actual)} holdings."
                    if any(
                        s["symbol"] == symbol and s["status"] == "Unavailable"
                        for s in rows
                    ):
                        message += " The stock is listed, but analysis is unavailable."
                    return message
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            issue = "I couldn't read a valid workflow status or published report."
            operation.update(operation.index, issue + " Retrying…", "waiting")
        if time.monotonic() >= end:
            message = f"Portfolio pushed, publication not yet verified. {issue} Ask “Is it done?” to check again."
            operation.update(operation.index, message, "delayed")
            return message
        time.sleep(min(20, max(0, end - time.monotonic())))
