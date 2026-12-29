"""Progress events correspond to completed backend calls, including publication."""

from time import monotonic
from uuid import uuid4

import yaml

STAGES = (
    "Validate holding and repository",
    "Analyse proposed portfolio",
    "Save portfolio and commit",
    "Build local dashboard",
    "Push to GitHub",
    "Refresh published dashboard",
    "Verify published holdings",
)


class Operation:
    def __init__(self, proposal, emit):
        self.proposal = proposal
        self.emit = emit
        self.started = monotonic()
        self.id = uuid4().hex
        self.index = 0
        self.before = len(yaml.safe_load(proposal.original))
        self.after = self.before + (1 if proposal.action == "add" else -1)
        self.detail = ""
        self.workflow = None
        self.dashboard = None
        self.commit = None
        self.state = "running"

    def update(self, index, detail="", state="running"):
        self.index, self.detail, self.state = index, detail, state
        self.emit(self.event())

    def event(self):
        stock = self.proposal.stock
        return {
            "kind": "workflow",
            "text": self.detail,
            "options": [],
            "operation": self.id,
            "name": stock["name"],
            "symbol": stock["symbol"],
            "action": self.proposal.action,
            "stages": STAGES,
            "stage": self.index,
            "state": self.state,
            "seconds": int(monotonic() - self.started),
            "before": self.before,
            "after": self.after,
            "dashboard": self.dashboard,
            "workflow": self.workflow,
            "commit": self.commit,
        }

    def status(self):
        if self.index >= len(STAGES):
            return self.detail
        return f"{self.proposal.stock['name']} ({self.proposal.stock['symbol']}) · Step {self.index + 1} of {len(STAGES)} — {STAGES[self.index]}. {self.detail}"
