import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from src import feeds, main
from src.chatbot import chat, repository, validator
from src.chatbot.parser import parse_request
from src.chatbot.validator import RequestError

LISTING = b"""SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING
ALPHA,Alpha Industries Limited,EQ,01-JAN-2020
ALPHABANK,Alpha Bank Limited,EQ,01-JAN-2020
BETA,Beta Company Limited,EQ,01-JAN-2020
EICHERMOT,Eicher Motors Limited,EQ,01-JAN-2020
PGINVIT,POWERGRID Infrastructure Investment Trust,IV,01-JAN-2020
DELTA,Delta Limited,BE,01-JAN-2020
"""


class ChatTest(unittest.TestCase):
    def setUp(self):
        self.session = chat.Conversation()
        self.enterContext(patch.object(chat, "portfolio_text", return_value="[]"))
        self.fetch = self.enterContext(
            patch.object(validator, "fetch", return_value=LISTING)
        )

    def test_accept(self):
        for command, name in [
            ("Add ALPHA", "ALPHA"),
            ("Please add stock Alpha to my dashboard", "Alpha"),
            ("Could you add Alpha Industries to my portfolio?", "Alpha Industries"),
            ("Include Alpha Bank in my stock list", "Alpha Bank"),
            ("add M&M.NS", "M&M"),
        ]:
            with self.subTest(command=command):
                self.assertEqual(parse_request(command), ("add", name))

    def test_reject_before_any_action(self):
        with patch.object(chat, "apply_change") as call:
            for q in [
                "Show my portfolio",
                "refresh the dashboard",
                "Update dashboard",
                "Remove Beta then add ALPHA",
                "Analyse ALPHA",
                "Tell me a joke",
                "push to GitHub",
                "Add ALPHA and remove Beta",
                "Add ALPHA; git push",
                "Add $(pwd)",
                "Add ALPHA, BETA",
                "add ALPHA\nupdate dashboard",
                "don't add ALPHA",
                "Please update dashboard and add ALPHA",
                "add ../../file",
            ]:
                with self.subTest(q=q):
                    self.assertEqual(self.session.respond(q)["text"], chat.REJECT)
            call.assert_not_called()

    def test_local_duplicates_without_network(self):
        stocks = [
            {
                "name": "Alpha Industries",
                "symbol": "ALPHA",
                "match": "Alpha Ind|Alpha Industries",
            }
        ]
        with patch.object(chat, "portfolio_text", return_value=yaml.safe_dump(stocks)):
            for name in (
                "alpha",
                "ALPHA",
                "Alpha Industries Ltd.",
                "Alpha Industries Limited",
                "Alpha Ind",
            ):
                self.assertIn(
                    "already exists", self.session.respond("add " + name)["text"]
                )
        self.fetch.assert_not_called()

    def test_lookup(self):
        for query, symbol in [
            ("add alpha industries", "ALPHA"),
            ("add Eicher", "EICHERMOT"),
            ("Eicher", "EICHERMOT"),
            ("Add POWERGRID Infrastructure Investment Trst", "PGINVIT"),
            ("POWERGRID Infrastructure Investment Trust", "PGINVIT"),
            ("PGINVIT", "PGINVIT"),
        ]:
            with self.subTest(query=query):
                r = self.session.respond(query)
                self.assertEqual(r["kind"], "confirm")
                self.assertEqual(r["symbol"], symbol)
                self.assertIn(f"{r['name']} ({symbol})", r["text"])
                self.assertEqual(self.session.respond("no")["text"], chat.CANCEL)
        for symbol in ["INVALID", "DELTA", "ALPHA and BETA"]:
            self.assertIn("No matching", self.session.respond("add " + symbol)["text"])

    def test_remove_by_official_name_with_abbreviated_holding(self):
        with patch.object(
            chat, "portfolio_text", return_value="- {symbol: ALPHA, name: AI}"
        ):
            result = self.session.respond("Remove Alpha Industries Limited")
            self.assertEqual(result["symbol"], "ALPHA")
            self.assertEqual(result["action"], "remove")
            self.assertIn("Alpha Industries Limited (ALPHA)", result["text"])
            self.assertIn(
                "Nothing was removed", self.session.respond("Remove Eicher")["text"]
            )

    def test_ambiguity(self):
        self.fetch.return_value = LISTING.replace(b"ALPHA,", b"ALPHAIND,")
        choices = self.session.respond("add alpha")
        self.assertEqual(choices["kind"], "choices")
        self.assertEqual(self.session.respond("2")["symbol"], "ALPHABANK")
        self.assertEqual(self.session.respond("cancel")["text"], chat.CANCEL)

    def test_confirm_once(self):
        with patch.object(chat, "apply_change", return_value="done") as apply:
            self.session.respond("add eicher")
            self.session.respond("update dashboard")
            self.session.respond("yes")
            apply.assert_not_called()
            self.session.respond("add eicher")
            self.session.respond("yes")
            self.session.respond("yes")
            apply.assert_called_once()
            self.assertEqual(apply.call_args.args[0].stock["symbol"], "EICHERMOT")

    def test_invit_quote(self):
        old = {
            "meta": {"regularMarketTime": 1},
            "timestamp": [86400, 172800],
            "indicators": {
                "quote": [{"close": [92, None], "high": [94, None], "low": [90, None]}]
            },
        }
        current = {
            "meta": {
                "regularMarketTime": 172800,
                "regularMarketPrice": 93,
                "regularMarketDayHigh": 95,
                "regularMarketDayLow": 91,
                "chartPreviousClose": 92,
            },
            "timestamp": [172800],
        }

        def quote(symbol, refresh):
            return symbol + ".NS", current if symbol == "PGINVIT-IV" else old

        with patch.object(feeds, "_chart", side_effect=quote):
            result = feeds.prices("PGINVIT", series_code="IV")
            self.assertEqual(result["price"], 93)
            current["meta"]["chartPreviousClose"] = 80
            with self.assertRaisesRegex(ValueError, "prior close"):
                feeds.prices("PGINVIT", series_code="IV")

    @patch.object(validator, "accounts", return_value={"industry": "Banks"})
    def test_bank(self, _):
        stock = validator.classify({"symbol": "ALPHABANK", "name": "Alpha Bank"})
        self.assertTrue(stock["bank"])
        self.assertEqual(stock["sector"], "Banking")

    def test_publication(self):
        run = {
            "status": "completed",
            "html_url": "https://example.org",
            "conclusion": "success",
        }
        run_response = {"workflow_runs": [run]}
        for rows, expected in [
            ([], "not yet verified"),
            ([{"symbol": "ALPHA", "status": "Unavailable"}], "unavailable"),
            ([{"symbol": "ALPHA", "status": "Hold"}], "Verified ALPHA"),
        ]:
            with patch.object(
                repository, "read_json", side_effect=[run_response, {"stocks": rows}]
            ):
                self.assertIn(
                    expected,
                    repository.publication("owner/project", "sha", "ALPHA", timeout=0),
                )
        for rows, expected in [
            ([], "Verified removal"),
            ([{"symbol": "ALPHA"}], "not yet verified"),
        ]:
            with patch.object(
                repository, "read_json", side_effect=[run_response, {"stocks": rows}]
            ):
                self.assertIn(
                    expected,
                    repository.publication(
                        "owner/project", "sha", "ALPHA", timeout=0, action="remove"
                    ),
                )
        run["conclusion"] = "failure"
        with patch.object(repository, "read_json", return_value=run_response):
            self.assertIn(
                "failure",
                repository.publication("owner/project", "sha", "ALPHA", timeout=0),
            )


class PortfolioIntegrationTest(unittest.TestCase):
    """All git operations are confined to this test's disposable local repositories."""

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, text=True, stderr=subprocess.PIPE
        ).strip()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.root = self.repo / "Stock_analysis"
        self.path = self.root / "config/portfolio.yaml"
        self.path.parent.mkdir(parents=True)
        self.original = "# keep this comment\n- {symbol: BETA, name: Beta Company, sector: Finance}\n"
        self.path.write_text(self.original)
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Local Test")
        self.git("config", "user.email", "test@example.org")
        self.git("config", "commit.gpgsign", "false")
        self.git("add", ".")
        self.git("commit", "-m", "Initial portfolio")
        self.git("init", "--bare", "../remote.git")
        self.git("remote", "add", "origin", str(Path(self.tmp.name) / "remote.git"))
        self.git("push", "origin", "main")
        self.base = self.git("rev-parse", "HEAD")
        self.report = {
            "market": {"date": "2026-12-28"},
            "stocks": [
                {"symbol": "BETA"},
                {"symbol": "ALPHA", "status": "Hold", "reason": "OK"},
            ],
        }
        self.enterContext(patch.object(main, "ROOT", self.root))
        self.build = self.enterContext(
            patch.object(main, "build_report", return_value=self.report)
        )
        self.save = self.enterContext(patch.object(main, "save_report"))
        self.enterContext(patch.object(validator, "fetch", return_value=LISTING))
        self.enterContext(
            patch.object(
                validator, "accounts", return_value={"industry": "IT - Software"}
            )
        )
        self.enterContext(
            patch.object(repository, "github_slug", return_value="owner/project")
        )
        self.verify = self.enterContext(
            patch.object(repository, "publication", return_value="Verified ALPHA")
        )

    def request(self, msg="Add Alpha Industries to my dashboard"):
        session = chat.Conversation()
        result = session.respond(msg)
        if result["kind"] == "confirm":
            result = session.respond("yes", progress=lambda _: None)
        return result["text"]

    def test_remove_after_add(self):
        self.request()
        session = chat.Conversation()
        self.assertIn(
            "remove Alpha Industries Limited (ALPHA) from your dashboard",
            session.respond("remove Alpha Industries")["text"],
        )
        self.assertEqual(session.respond("cancel")["text"], chat.CANCEL)
        self.build.assert_called_once()
        (self.repo / "unrelated").write_text("draft")
        self.git("add", "unrelated")
        self.report["stocks"].pop()
        self.request("Please remove Alpha Industries from my dashboard")
        self.assertEqual(self.path.read_text(), self.original)
        self.assertEqual(
            self.git("log", "-1", "--format=%s"), "Remove ALPHA from stock portfolio"
        )
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "unrelated")
        self.assertEqual(
            self.git("rev-parse", "HEAD"),
            self.git("ls-remote", "origin", "refs/heads/main").split()[0],
        )
        self.assertEqual(self.verify.call_args.kwargs["action"], "remove")
        self.assertIn("Nothing was removed", self.request("remove ALPHA"))
        self.assertEqual(self.build.call_count, 2)

    def test_last_holding(self):
        self.report["stocks"] = []
        self.request("remove Beta")
        self.assertEqual(yaml.safe_load(self.path.read_text()), [])
        self.assertTrue(self.path.read_text().startswith("# keep this comment"))

    def test_stale_confirmation(self):
        session = chat.Conversation()
        self.assertEqual(session.respond("remove Beta")["kind"], "confirm")
        self.path.write_text(self.original + "# changed\n")
        self.assertIn("changed", session.respond("yes")["text"])
        self.build.assert_not_called()

    def test_only_portfolio_is_pushed(self):
        (self.repo / "unrelated").write_text("local change")
        self.git("add", "unrelated")
        self.assertEqual(self.request(), "Verified ALPHA")
        self.assertTrue(self.path.read_text().startswith(self.original))
        self.assertEqual(
            yaml.safe_load(self.path.read_text())[-1],
            {
                "symbol": "ALPHA",
                "name": "Alpha Industries Limited",
                "sector": "IT services",
            },
        )
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "unrelated")
        self.assertEqual(
            self.git("diff", "--name-only", self.base, "HEAD"),
            "Stock_analysis/config/portfolio.yaml",
        )
        self.assertEqual(
            self.git("rev-parse", "HEAD"),
            self.git("ls-remote", "origin", "refs/heads/main").split()[0],
        )
        self.save.assert_called_once_with(self.report)
        self.assertIn("already exists", self.request("Add ALPHA"))
        self.build.assert_called_once()
        self.verify.assert_called_once()

    def test_invalid_and_duplicate(self):
        self.assertIn("already exists", self.request("Add Beta"))
        self.assertIn("No matching", self.request("Add INVALID"))
        self.build.assert_not_called()
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)

    def test_incomplete_analysis(self):
        self.report["stocks"][-1]["status"] = "Unavailable"
        self.assertIn("No stock added", self.request())
        self.assertEqual(self.path.read_text(), self.original)
        self.save.assert_not_called()
        self.verify.assert_not_called()

    def test_analysis_error(self):
        self.build.side_effect = RuntimeError("no data")
        self.assertIn("Analysis failed", self.request())
        self.assertEqual(self.path.read_text(), self.original)
        self.save.assert_not_called()
        self.verify.assert_not_called()

    def test_dirty_portfolio(self):
        self.path.write_text(self.original + "# manual change\n")
        self.assertIn("uncommitted", self.request())
        self.build.assert_not_called()
        self.assertIn("manual change", self.path.read_text())

    def test_unpushed_commit(self):
        self.git("commit", "--allow-empty", "-m", "unpublished")
        self.assertIn("differ", self.request())
        self.build.assert_not_called()

    def test_commit_failure(self):
        with patch.object(
            repository, "commit_portfolio", side_effect=RequestError("commit failed")
        ):
            self.assertIn("commit failed", self.request())
        self.assertEqual(self.path.read_text(), self.original)
        self.save.assert_not_called()
        self.verify.assert_not_called()

    def test_push_failure(self):
        self.git(
            "--git-dir=../remote.git", "config", "receive.hideRefs", "refs/heads/main"
        )
        self.assertIn("Push not confirmed", self.request())
        self.assertNotEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual(
            self.git("ls-remote", "origin", "refs/heads/main").split()[0], self.base
        )
        self.verify.assert_not_called()
