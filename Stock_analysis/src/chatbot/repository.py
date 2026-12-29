"""Restrict publishing to one tracked portfolio file on the current main branch."""

import json
import os
import re
import subprocess
import time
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


def publication(slug, commit, symbol, timeout=360, action="add"):
    """Confirm the matching Actions run and the report consumed by GitHub Pages."""
    workflow = f"https://github.com/{slug}/actions/workflows/stock-refresh.yml"
    endpoint = f"https://api.github.com/repos/{slug}/actions/workflows/stock-refresh.yml/runs?head_sha={commit}"
    feed = f"https://raw.githubusercontent.com/{slug}/stock-data/latest.json"
    deadline = time.monotonic() + timeout
    url = workflow
    try:
        while True:
            try:
                runs = read_json(endpoint)["workflow_runs"]
                if runs:
                    run = runs[0]
                    url = run["html_url"]
                    if run["status"] == "completed":
                        if run["conclusion"] != "success":
                            return f"Portfolio pushed. Dashboard workflow {run['conclusion']}. Check {url}"
                        report = read_json(f"{feed}?check={int(time.time())}")
                        row = next(
                            (s for s in report["stocks"] if s["symbol"] == symbol), None
                        )
                        if action == "remove" and row is None:
                            owner, repo = slug.split("/")
                            return f"Verified removal of {symbol} from the published dashboard. https://{owner}.github.io/{repo}/Stock_analysis/dashboard/"
                        if action == "add" and row:
                            if row["status"] == "Unavailable":
                                return f"{symbol} published, but analysis is unavailable. Check {url}"
                            owner, repo = slug.split("/")
                            return f"Verified {symbol} in the published dashboard data. https://{owner}.github.io/{repo}/Stock_analysis/dashboard/"
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if time.monotonic() >= deadline:
                break
            time.sleep(min(15, max(0, deadline - time.monotonic())))
    except KeyboardInterrupt:
        pass
    return f"Portfolio pushed. Dashboard publication not yet verified. Check {url}"
