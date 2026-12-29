import threading
import unittest
from unittest.mock import patch

import yaml

from src.chatbot import chat, repository, status
from src.chatbot.portfolio import Proposal
from src.chatbot.validator import RequestError
from src.chatbot.workflow import Operation

ALPHA = {"symbol": "ALPHA", "name": "Alpha Bank"}
OLD = {"symbol": "EICHERMOT", "name": "Eicher Motors Limited"}
SHA = "1" * 40
RUN = {
    "html_url": "https://github.com/owner/project/actions/runs/3",
    "status": "completed",
    "conclusion": "success",
    "head_sha": SHA,
}
REPORT = {
    "stocks": [dict(ALPHA, status="Hold")],
    "generated": "2026-12-29T07:53:35+05:30",
    "source_sha": SHA,
    "market": {"series": [1]},
}


class DiagnosticTest(unittest.TestCase):
    def setUp(self):
        self.session = chat.Conversation()
        self.edit = self.enterContext(patch.object(chat, "apply_change"))
        self.enterContext(
            patch.object(chat, "portfolio_text", return_value=yaml.safe_dump([ALPHA]))
        )
        self.enterContext(
            patch.object(status, "recent", return_value=([ALPHA, OLD], OLD))
        )
        self.enterContext(patch.object(status, "local_report", return_value=["ALPHA"]))
        self.remote = self.enterContext(
            patch.object(status, "remote_portfolio", return_value=(SHA, [ALPHA]))
        )
        self.enterContext(
            patch.object(repository, "github_slug", return_value="owner/project")
        )
        self.enterContext(patch.object(repository, "git", return_value=SHA))
        self.run_info = self.enterContext(
            patch.object(repository, "workflow_run", return_value=RUN)
        )
        self.public = self.enterContext(
            patch.object(repository, "published", return_value=REPORT)
        )

    def tearDown(self):
        self.edit.assert_not_called()

    def ask(self, text):
        return self.session.respond(text, lambda _: None)["text"]

    def test_status_is_read_only_and_discards_confirmation(self):
        self.assertIn("remove Alpha", self.ask("Remove ALPHA"))
        for question in [
            "Still i can see the Eicher",
            "i can still see the Eicher Motors Limited in my dashboard",
            "Why is Eicher still showing?",
            "Is it done?",
            "Why wasn't it removed?",
        ]:
            answer = self.ask(question)
            self.assertIn("EICHERMOT", answer)
            self.assertIn("published report — absent", answer)
            self.assertIn("Refresh", answer)
        self.assertIn("No change is pending", self.ask("yes"))

    def test_questions(self):
        for question in [
            "Hi",
            "Thanks",
            "Help",
            "What can you do?",
            "Show my stocks",
            "How many stocks do I have?",
            "Show my portfolio",
        ]:
            self.assertNotEqual(self.ask(question), chat.REJECT)
        self.public.assert_not_called()
        for question in [
            "When was it last refreshed?",
            "What is happening?",
            "Why is there a delay?",
            "Did the push succeed?",
            "Is my dashboard updated?",
            "Is Alpha already added?",
        ]:
            self.assertIn("GitHub has commit", self.ask(question))
        self.assertIn("published report — present", self.ask("Is Alpha already added?"))

    def test_unverified_is_never_success(self):
        for run, expected in [
            (dict(RUN, status="queued"), "in progress"),
            (dict(RUN, conclusion="failure"), "failure"),
            (None, "couldn't verify the workflow"),
        ]:
            self.run_info.return_value = run
            self.assertIn(expected, self.ask("Check status"))
        self.run_info.return_value = RUN
        self.public.return_value = dict(REPORT, source_sha="stale")
        self.assertIn("doesn't match", self.ask("Check status"))
        self.public.side_effect = OSError()
        self.assertIn("couldn't verify the published", self.ask("Check status"))
        self.remote.return_value = (SHA, [])
        self.assertIn("differ", self.ask("Check status"))

    def test_active_change_accepts_questions_and_blocks_second_edit(self):
        events = []
        dispatch = chat.Dispatcher(events.append)
        started = threading.Event()
        finish = threading.Event()

        def slow(proposal, op):
            op.update(5, "Waiting for the refresh.")
            started.set()
            finish.wait(5)
            return "done"

        with patch.object(chat, "apply_change", side_effect=slow) as apply:
            dispatch.submit("Remove Alpha")
            dispatch.submit("yes")
            self.assertTrue(started.wait(2))
            try:
                dispatch.submit("Is it done?")
                self.assertIn("Step 6", events[-1]["text"])
                dispatch.submit("Remove Alpha")
                dispatch.submit("yes")
                self.assertIn("running", events[-1]["text"])
                apply.assert_called_once()
            finally:
                finish.set()
                dispatch.worker.join(2)
            self.assertEqual(events[-1]["kind"], "result")


class VerificationTest(unittest.TestCase):
    def verify(self, report, run=RUN, action="remove"):
        self.events = []
        proposal = Proposal(
            action, OLD, yaml.safe_dump([ALPHA, OLD] if action == "remove" else [ALPHA])
        )
        op = Operation(proposal, self.events.append)
        with patch.object(
            repository, "read_json", side_effect=[{"workflow_runs": [run]}, report]
        ):
            return repository.publication(
                "owner/project",
                SHA,
                "EICHERMOT",
                action=action,
                expected=["ALPHA"] if action == "remove" else ["ALPHA", "EICHERMOT"],
                operation=op,
                timeout=0,
            )

    def test_full_report_required(self):
        for bad in [
            dict(REPORT, source_sha="other"),
            dict(REPORT, stocks=[]),
            dict(REPORT, stocks=[dict(OLD, status="Hold")]),
            {},
            dict(REPORT, market=None),
        ]:
            self.assertIn("not yet verified", self.verify(bad))
            self.assertEqual(self.events[-1]["state"], "delayed")
        self.assertIn("Removed Eicher", self.verify(REPORT))
        self.assertEqual([e["stage"] for e in self.events], [5, 6, 7])
        self.assertEqual(self.events[-1]["state"], "done")

    def test_failed_or_pending_run(self):
        self.assertIn(
            "not yet verified", self.verify(REPORT, dict(RUN, status="in_progress"))
        )
        with self.assertRaisesRegex(RequestError, "failure"):
            self.verify(REPORT, dict(RUN, conclusion="failure"))

    def test_added_but_unavailable(self):
        listed = dict(
            REPORT, stocks=[*REPORT["stocks"], dict(OLD, status="Unavailable")]
        )
        self.assertIn("analysis is unavailable", self.verify(listed, action="add"))
