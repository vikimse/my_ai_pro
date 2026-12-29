"""Apply one explicitly confirmed portfolio edit, preserving other holdings."""

import fcntl
from dataclasses import dataclass

import yaml

from .. import main
from . import repository
from .validator import RequestError, classify


@dataclass(frozen=True)
class Proposal:
    action: str
    stock: dict
    original: str


def edit_yaml(original, stocks, action, stock):
    if action == "add":
        expected = [*stocks, stock]
        addition = yaml.safe_dump(
            stock,
            default_flow_style=True,
            sort_keys=False,
            allow_unicode=True,
            width=1000,
        ).strip()
        if stocks:
            updated = original.rstrip("\n") + "\n- " + addition + "\n"
        else:
            node = yaml.compose(original)
            updated = original[: node.start_mark.index] + "- " + addition + "\n"
    elif action == "remove":
        code = stock["symbol"]
        indices = [i for i, s in enumerate(stocks) if s["symbol"] == code]
        if len(indices) != 1:
            raise RequestError("That holding changed. Please start again.")
        index = indices[0]
        expected = stocks[:index] + stocks[index + 1 :]
        # Keep the original text and comments on all other entries.
        seq = yaml.compose(original)
        if seq.flow_style:
            updated = yaml.safe_dump(expected, sort_keys=False)
        else:
            node = seq.value[index]
            lines = original.splitlines(keepends=True)
            first = node.start_mark.line
            last = max(value.end_mark.line for _, value in node.value)
            if node.flow_style:
                last = node.end_mark.line
            del lines[first : last + 1]
            updated = "".join(lines)
            if not expected:
                updated = updated.rstrip("\n") + "\n[]\n"
    else:
        raise RequestError("Unsupported change.")
    if yaml.safe_load(updated) != expected:
        raise RequestError(
            "Could not safely edit this portfolio format. No changes made."
        )
    return updated, expected


def apply_change(proposal, progress):
    root = main.ROOT
    (root / ".cache").mkdir(exist_ok=True)
    with (root / ".cache/add-stock.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RequestError("Another portfolio change is in progress.") from exc
        slug, commit = _apply(root, proposal, progress)
    progress("Checking the published report. This can take a few minutes.")
    return repository.publication(
        slug, commit, proposal.stock["symbol"], action=proposal.action
    )


def _apply(root, proposal, progress):
    path = root / "config/portfolio.yaml"
    action, stock, original = proposal.action, proposal.stock, proposal.original
    code = stock["symbol"]
    if path.read_text() != original:
        raise RequestError(
            "The portfolio changed after your request. Please start again."
        )
    stocks = yaml.safe_load(original)
    if action == "add" and any(s["symbol"] == code for s in stocks):
        raise RequestError(f"{code} already exists in your portfolio.")
    slug, base = repository.preflight(root)
    progress("Checking prices and running the portfolio analysis…")
    if action == "add":
        stock = classify(stock)
    updated, new_stocks = edit_yaml(original, stocks, action, stock)
    try:
        report = main.build_report(new_stocks)
    except (ValueError, RuntimeError, KeyError, OSError) as exc:
        raise RequestError("Analysis failed. The portfolio hasn’t changed.") from exc
    if not report["market"]:
        raise RequestError("Market data unavailable. No changes made.")
    if [r["symbol"] for r in report["stocks"]] != [s["symbol"] for s in new_stocks]:
        raise RequestError("Report and portfolio differ. No changes made.")
    if action == "add":
        row = report["stocks"][-1]
        if row["status"] == "Unavailable":
            raise RequestError(
                f"Could not complete analysis for {code}. {row['reason']}. No stock added."
            )
        progress(f"Analysis complete for {code}. Signal: {row['status']}.")
    if repository.preflight(root) != (slug, base) or path.read_text() != original:
        raise RequestError(
            "The portfolio or repository changed during analysis. Please start again."
        )
    main.write(path, updated)
    try:
        commit = repository.commit_portfolio(root, code, base, action)
    except (RequestError, KeyboardInterrupt):
        if (
            path.read_text() == updated
            and repository.git(root, "rev-parse", "HEAD") == base
        ):
            main.write(path, original)
        raise
    try:
        main.save_report(report)
    except Exception as exc:
        raise RequestError(
            f"Saved local commit {commit[:7]}, but dashboard generation failed. Push stopped. Check git status."
        ) from exc
    progress(f"Local dashboard updated from {len(stocks)} to {len(new_stocks)} stocks.")
    repository.push(root, commit)
    verb = "Added" if action == "add" else "Removed"
    progress(f"{verb} {code} and pushed commit {commit[:7]} to main.")
    return slug, commit
