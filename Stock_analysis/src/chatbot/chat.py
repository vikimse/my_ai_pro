"""One confirmation state machine shared by the terminal and macOS app."""

import json
import logging
import sys

import yaml

from .. import main
from .parser import parse_request
from .portfolio import Proposal, apply_change
from .validator import RequestError, candidates

REJECT = "I don't have any data related to your query. I can only help you add or remove stocks."
CANCEL = "Cancelled. Your portfolio hasn’t changed."


def reply(text, kind="message", options=None):
    return {"text": text, "kind": kind, "options": options or []}


def portfolio_text():
    return (main.ROOT / "config/portfolio.yaml").read_text()


def label(stock):
    return f"{stock['name']} ({stock['symbol']})"


class Conversation:
    def __init__(self):
        self.pending = None
        self.choices = []

    def respond(self, text, progress=print):
        try:
            return self._respond(text.strip(), progress)
        except RequestError as error:
            return reply(str(error), "notice")
        except Exception:
            logging.getLogger(__name__).exception("Portfolio request failed")
            return reply(
                "Unable to complete the request. Check the connection and repository status before retrying.",
                "notice",
            )

    def _respond(self, text, progress):
        word = text.casefold()
        pending, choices = self.pending, self.choices
        # Consume a decision once. Unrelated replies cannot leave a hidden
        # confirmation active for a later "yes".
        self.pending = None
        self.choices = []
        if word in {"cancel", "no", "n"}:
            return reply(CANCEL if pending or choices else "No change is pending.")
        if word in {"yes", "y", "confirm"}:
            if not pending:
                return reply(
                    "No change is pending. Enter an add or remove request first."
                )
            return reply(apply_change(pending, progress), "result")
        if choices:
            for index, choice in enumerate(choices, 1):
                if word in (
                    str(index),
                    choice.stock["symbol"].casefold(),
                    label(choice.stock).casefold(),
                ):
                    return self._confirm(choice)
        request = parse_request(text)
        if not request:
            return reply(REJECT)
        action, target = request
        original = portfolio_text()
        stocks = yaml.safe_load(original)
        if not isinstance(stocks, list):
            raise RequestError("The portfolio configuration could not be read.")
        found = candidates(action, target, stocks)
        if not found:
            if action == "lookup":
                return reply(REJECT)
            return reply(
                "No matching NSE equity or InvIT found. Enter one company name or symbol."
            )
        # Name-only lookups may propose an addition, never a removal.
        proposals = [
            Proposal("add" if action == "lookup" else action, stock, original)
            for stock in found
        ]
        if len(proposals) > 1:
            self.choices = proposals[:10]
            return reply(
                "Which stock did you mean? Choose a match or enter a more specific name.",
                "choices",
                [label(c.stock) for c in self.choices],
            )
        return self._confirm(proposals[0])

    def _confirm(self, proposal):
        if proposal.original != portfolio_text():
            return reply("The portfolio changed. Please repeat your request.", "notice")
        stock = proposal.stock
        if proposal.action == "add":
            if any(
                s["symbol"] == stock["symbol"]
                for s in yaml.safe_load(proposal.original)
            ):
                return reply(
                    f"{label(stock)} already exists in your portfolio. No changes made."
                )
            prompt = f"Do you want to add {label(stock)} to your dashboard?"
        else:
            prompt = f"Do you want to remove {label(stock)} from your dashboard?"
        self.pending = proposal
        return {
            **reply(prompt, "confirm"),
            "action": proposal.action,
            "symbol": stock["symbol"],
            "name": stock["name"],
        }


def run():
    session = Conversation()
    if sys.stdin.isatty() and sys.stdout.isatty():
        from prompt_toolkit import PromptSession
        from rich.console import Console
        from rich.panel import Panel

        console = Console()
        console.print(
            Panel(
                "Add or remove one stock by name or symbol. Type exit to close.\n"
                "Only confirmed changes are pushed to GitHub.",
                title="MyStockBro Chat",
                border_style="cyan",
                expand=False,
            )
        )
        read = PromptSession().prompt

        def output(message):
            console.print(message, markup=False, highlight=False)
    else:
        output = print
        read = input
        output(
            "MyStockBro Chat | Add or remove one stock. Confirm to push. Type exit to close."
        )
    while True:
        try:
            text = read("You > ").strip()
            if text.casefold() in {"exit", "quit"}:
                return 0
            if not text:
                continue
            result = session.respond(text, output)
            output(result["text"])
            if result["kind"] == "confirm":
                output(
                    "Type yes to update the portfolio and push to GitHub, or no to cancel."
                )
            elif result["kind"] == "choices":
                for i, name in enumerate(result["options"], 1):
                    output(f"  {i}. {name}")
        except (EOFError, KeyboardInterrupt):
            return 0


def desktop():
    """Serve newline-delimited JSON over the app's private process pipes."""
    session = Conversation()
    (main.ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=main.ROOT / "logs/mystockbro.log", level=logging.INFO)

    def send(event):
        try:
            event["count"] = len(yaml.safe_load(portfolio_text()))
        except (OSError, TypeError, yaml.YAMLError):
            pass
        # Closing the window must not interrupt an already confirmed push.
        try:
            print(json.dumps(event, ensure_ascii=False), flush=True)
        except BrokenPipeError:
            pass

    send(reply("Ready", "ready"))
    for line in sys.stdin:
        text = json.loads(line)
        if isinstance(text, str):
            send(session.respond(text, lambda msg: send(reply(msg, "progress"))))
