# MyStock Dashboard

Manage one NSE stock or infrastructure investment trust (InvIT) at a time from the Mac app or Terminal. Both interfaces use the same local Python chatbot. It looks up the company, shows its name and symbol, and waits for your confirmation.

**Confirming a change updates your local dashboard and pushes the portfolio file to GitHub.** If the repository is public, anyone can read [config/portfolio.yaml](config/portfolio.yaml), including any quantities or purchase prices you enter. Removing a holding leaves earlier Git commits and local history intact.

## Start chatting

**Mac app** — Open **MyStock Dashboard** from Spotlight or run this command.

```sh
open "$HOME/Applications/MyStock Dashboard.app"
```

**Terminal** — From the `Stock_analysis` directory, run the installed command.

```sh
.venv/bin/mystockbro chat
```

If this is your first time using the project, follow [Installation](#installation) first.

## Use the chatbot

Replace the fictional names and symbols below with a real company name or NSE symbol.

| What you want to do | What to enter or select |
|---|---|
| Add a stock by name | `Add Company A` or `Please add Company A to my dashboard` |
| Add by symbol | `Add COMPANYA` |
| Look up a possible addition | Type just the name or symbol |
| Remove a holding | `Remove Company B` or `Remove COMPANYB` |
| Choose between matches | Click a match or type its number or symbol |
| Approve the displayed change | Click **Yes, add** or **Yes, remove**, or type `yes` |
| Cancel | Click **Cancel** or type `no` |
| Leave the terminal chat | Type `exit` or `quit` |

**Try it without changing anything.** Enter `Remove` followed by the name of a current holding. Check the company name and symbol in the prompt, then select **Cancel**. The portfolio stays unchanged.

The chatbot flags duplicate additions and missing holdings. If several names match, selecting one brings up a separate confirmation. A new request clears the previous confirmation. Only confirmed additions and removals can edit the portfolio. Questions never change the portfolio, trigger a refresh job or retry a push.

## Ask about your dashboard

| Try saying | What the chat checks |
|---|---|
| `Hi`, `Help` or `What can you do?` | A short introduction and examples |
| `Show my stocks` or `How many stocks do I have?` | Current local names, symbols or count |
| `I can still see Company A` | Whether the holding appears locally, on GitHub and in the published report |
| `Is it done?` or `Why is there a delay?` | The active step or the last change and its publication status |
| `Did the push succeed?` | Local and remote commits and holdings |
| `When was the dashboard last refreshed?` | The published report timestamp in your local time |

The Mac app also has **Check status**, **My holdings** and **Open dashboard** shortcuts. During a confirmed change, you can ask about its progress or check your holdings. Wait for the current change to finish before starting another. The chat remembers the most recent holding in your session and can look up names from the last five portfolio revisions after a restart.

The workflow card shows seven steps, elapsed time and the commit when available. Green marks completed steps, a rotating blue icon marks the active step and grey marks upcoming work. Amber means verification is delayed or retrying. Red marks the step that stopped. A timeout leaves the update unverified. See [publication checks](#check-a-delayed-update).

## How a change reaches the dashboard

1. **Match the stock.** The chatbot checks the local portfolio and, when needed, the NSE equity and InvIT directories. It can match a symbol, a company name, a saved alias or a close spelling.
2. **Ask for confirmation.** The chatbot displays the proposed action, company name and NSE symbol. Cancelling ends the request here.
3. **Validate and analyse.** After confirmation, the chatbot checks that the portfolio has not changed and that local `main` matches GitHub. It analyses the proposed holdings in memory. A failed validation or analysis stops the edit.
4. **Save locally.** The chatbot commits only `config/portfolio.yaml`, regenerates `output/index.html` and saves a snapshot under `input/history/`.
5. **Publish.** The chatbot pushes the commit to `main`. The [GitHub Actions workflow](../.github/workflows/stock-refresh.yml) runs the analysis again and publishes `latest.json` on the `stock-data` branch.
6. **Verify.** The chatbot waits up to six minutes for a successful workflow, a report stamped with the same commit and an exact match for the proposed holdings. An open dashboard checks for published changes every 30 seconds while visible and again when you return to the tab.

## Check a delayed update

| What you see | What to do |
|---|---|
| The commit was pushed, but the old list is visible | Open **GitHub → Actions → Refresh stock analysis** and find the run for the commit shown in chat. If it is running, wait for it to finish. |
| The chatbot verified the change, but the browser still shows old holdings | Ask **Check status**, then click **Refresh** on the published dashboard. Compare the report timestamp and holdings count. For a saved local page, reopen `output/index.html`. |
| Publication is unverified or the workflow failed | Check the workflow link in chat. A timeout means verification stopped. The job may still finish. Avoid repeating the request until you check the result. |
| The push failed | Run `git status -sb` and `git log -1 --oneline`. A local commit may already exist. Check Git access and branch state before retrying the push. |
| The Mac app says it is disconnected | Check that the project and `.venv/bin/python` still exist. If the checkout moved, rebuild and reinstall the app. |

## Installation

Run the commands from the `Stock_analysis` directory inside a Git clone. Use Python 3.11 or newer and Git with a configured author name and email. For confirmed changes, the GitHub `origin` must allow pushes without an interactive password prompt. Keep `main` in sync with `origin/main` and save any manual edits to the portfolio first.

### Python package and terminal chat

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/mystockbro chat
```

The editable install reads [pyproject.toml](pyproject.toml) and includes the terminal chat dependencies. Installing only `requirements.txt` leaves out the terminal interface libraries.

### Mac desktop app

Use macOS 14 or newer with Xcode Command Line Tools. After installing the Python package, exit the terminal chat and run these commands.

```sh
.venv/bin/python desktop/build.py
mkdir -p "$HOME/Applications"
ditto "build/MyStock Dashboard.app" "$HOME/Applications/MyStock Dashboard.app"
open "$HOME/Applications/MyStock Dashboard.app"
```

The app launches Python from this checkout. Keep the project folder and its virtual environment in place. No local web server is required for the chat window.

## Technology and dependencies

| Component | Technology and purpose |
|---|---|
| Desktop | SwiftUI and AppKit render the chat window. The app exchanges JSON messages with a local Python process over private pipes. |
| Chat logic | Python uses rules and name matching to interpret requests. No AI API key or language model is required for chat. |
| Terminal | `prompt-toolkit` handles input and `rich` formats messages. |
| Portfolio and financials | `PyYAML` reads and writes holdings. `beautifulsoup4` parses financial statements. |
| Online data | NSE supplies listings, Yahoo Finance supplies price history, Screener.in supplies financials and Google News RSS supplies headlines. These services require internet access. |
| Publishing | Git pushes confirmed changes. GitHub Actions builds the report, the GitHub API provides workflow status and GitHub Pages displays the dashboard. Publication checks need public access to the workflow and report. |

See the [project README](README.md) for portfolio configuration, analysis rules and dashboard features.
