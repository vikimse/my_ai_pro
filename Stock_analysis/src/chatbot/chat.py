"""One confirmation state machine shared by the terminal and macOS app."""

import json
import logging
import sys
import threading

import yaml

from .. import main
from . import repository, status
from .parser import parse_request
from .portfolio import Proposal, apply_change
from .validator import RequestError, candidates
from .workflow import Operation

REJECT = "I can only help with portfolio changes and status checks. Try “Show my stocks” or “Check status”."
CANCEL = "Cancelled. Your portfolio hasn’t changed."


def reply(text, kind="message", options=None):
    return {"text": text, "kind": kind, "options": options or []}


def portfolio_text():
    return (main.ROOT / "config/portfolio.yaml").read_text()


def label(stock):
    return f"{stock['name']} ({stock['symbol']})"


class Conversation:
    def __init__(self, events=None):
        self.events = events
        self.last_stock = None
        self.operation = None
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

    def execute(self, proposal, progress):
        def emit(event):
            if self.events:
                self.events(event)
            else:
                step = event["stage"]
                title = (
                    event["stages"][step] if step < len(event["stages"]) else "Complete"
                )
                progress(f"{title} · {event['text']}")

        op = self.operation = Operation(proposal, emit)
        self.last_stock = proposal.stock
        try:
            result = apply_change(proposal, op)
            return dict(
                reply(result, "result"), dashboard=op.dashboard, workflow=op.workflow
            )
        except Exception as exc:
            if isinstance(exc, RequestError):
                message = str(exc)
            else:
                logging.getLogger(__name__).exception("Operation failed")
                message = (
                    "I couldn't complete the change. Check status before trying again."
                )
            op.update(op.index, message, "failed")
            return dict(reply(message, "notice"), workflow=op.workflow)

    def information(self, text, query, progress, running=False):
        if query == "hello":
            return reply("Hello! " + status.HELP)
        if query == "help":
            return reply(status.HELP)
        if query == "thanks":
            return reply(
                "You're welcome! Let me know if you'd like to check another holding."
            )
        if running and query == "status":
            return reply("Yes, I checked the active change. " + self.operation.status())
        if running and query not in {"list", "count"}:
            return reply(
                "A change is running. You can ask “Is it done?” or check your holdings while you wait."
            )
        stocks = yaml.safe_load(portfolio_text())
        if query in {"list", "count"}:
            heading = (
                f"Your local portfolio has {len(stocks)} holdings."
                if len(stocks) != 1
                else "Your local portfolio has one holding."
            )
            if query == "list":
                heading += "\n" + "\n".join(label(s) for s in stocks)
            return reply(heading)
        progress(
            "Yes, I’ll check your local dashboard, GitHub and the published report."
        )
        message, links, self.last_stock = status.diagnose(text, stocks, self.last_stock)
        if self.operation and self.operation.state == "failed":
            message += "\n\nThe last attempt stopped here — " + self.operation.detail
        return dict(reply(message, "status"), **links)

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
            return self.execute(pending, progress)
        if choices:
            for index, choice in enumerate(choices, 1):
                if word in (
                    str(index),
                    choice.stock["symbol"].casefold(),
                    label(choice.stock).casefold(),
                ):
                    return self._confirm(choice)
        query = status.intent(text)
        if query:
            return self.information(text, query, progress)
        request = parse_request(text)
        if not request:
            return reply(REJECT)
        action, target = request
        original = portfolio_text()
        stocks = yaml.safe_load(original)
        if not isinstance(stocks, list):
            raise RequestError("The portfolio configuration could not be read.")
        if action in {"add", "remove"}:
            progress("I’ll check your holdings and match the stock name or symbol.")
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
    if sys.stdin.isatty() and sys.stdout.isatty():
        from prompt_toolkit import PromptSession
        from rich.console import Console
        from rich.panel import Panel

        console = Console()
        console.print(
            Panel(
                "Try Add, Remove, My holdings or Check status. Type exit to close.\n"
                "Only confirmed changes are pushed to GitHub.",
                title="MyStock Dashboard",
                border_style="cyan",
                expand=False,
            )
        )
        from prompt_toolkit.patch_stdout import patch_stdout

        prompt = PromptSession()

        def read(label):
            with patch_stdout():
                return prompt.prompt(label)

        def output(message):
            console.print(message, markup=False, highlight=False)
    else:
        output = print
        read = input
        output(
            "MyStock Dashboard | Add or remove one stock. Confirm to push. Type exit to close."
        )

    def display(result):
        if result["kind"] == "workflow":
            n = result["stage"]
            steps = result["stages"]
            title = (
                f"{n + 1}/{len(steps)} {steps[n]}" if n < len(steps) else "Completed"
            )
            output(f"{title} · {result['text']}")
            return
        output(result["text"])
        if result["kind"] == "confirm":
            output(
                "Type yes to update the portfolio and push to GitHub, or no to cancel."
            )
        elif result["kind"] == "choices":
            for i, name in enumerate(result["options"], 1):
                output(f"  {i}. {name}")
        for link in ("dashboard", "workflow"):
            if result.get(link):
                output(result[link])

    session = Dispatcher(display)
    while True:
        try:
            text = read("You > ").strip()
            if text.casefold() in {"exit", "quit"}:
                break
            if text:
                session.submit(text)
        except (EOFError, KeyboardInterrupt):
            break
    if session.worker and session.worker.is_alive():
        output("Finishing your confirmed change before closing.")
        session.worker.join()
    return 0


class Dispatcher:
    """Only a confirmed edit runs in the background. Other input stays read-only."""

    def __init__(self, send):
        self.send = send
        self.session = Conversation(send)
        self.worker = None

    def submit(self, text):
        session = self.session

        def progress(msg):
            self.send(reply(msg, "progress"))

        if self.worker and self.worker.is_alive():
            try:
                if session.operation is None:
                    self.send(reply("I’m starting the confirmed change."))
                else:
                    self.send(
                        session.information(
                            text, status.intent(text), progress, running=True
                        )
                    )
            except (OSError, TypeError, yaml.YAMLError):
                self.send(
                    reply("I couldn’t read your holdings. Try again shortly.", "notice")
                )
        elif session.pending and text.strip().casefold() in {"y", "yes", "confirm"}:
            proposal, session.pending = session.pending, None
            session.operation = None

            def work():
                self.send(session.execute(proposal, progress))

            self.worker = threading.Thread(target=work)
            self.worker.start()
        else:
            self.send(session.respond(text, progress))


def desktop():
    """Serve newline-delimited JSON over the app's private process pipes."""
    (main.ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=main.ROOT / "logs/mystockbro.log", level=logging.INFO)
    lock = threading.Lock()

    def send(event):
        with lock:
            try:
                event["count"] = len(yaml.safe_load(portfolio_text()))
            except (OSError, TypeError, yaml.YAMLError):
                pass
            try:
                print(json.dumps(event, ensure_ascii=False), flush=True)
            except BrokenPipeError:
                pass

    try:
        url = repository.dashboard_url(repository.github_slug(main.ROOT))
    except RequestError:
        url = None
    send(dict(reply("Ready", "ready"), dashboard=url))
    session = Dispatcher(send)
    for line in sys.stdin:
        text = json.loads(line)
        if isinstance(text, str):
            session.submit(text)
