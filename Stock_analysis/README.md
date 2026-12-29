## Project objective

MyStock Dashboard is a local Python application for reviewing an NSE stock portfolio. It combines price trends, quarterly results and important company updates in a single HTML dashboard. Each holding has a signal and a short explanation so you can see which stocks warrant attention.

## Proposed workflow

1. Run the portfolio analysis prompt.
2. Read the holdings and screening rules from `config/`.
3. Retrieve prices, market indices, financial statements, headlines and recent announcements.
4. Check data freshness, compare valuations and apply the rules to each holding.
5. Compare each signal with the previous run and save the reports in `input/`.
6. Refresh `output/index.html` and open it in the browser.

## Proposed project structure

```text
Stock_analysis/
├── README.md
├── mystockbro                  Command-line launcher
├── requirements.txt            Analysis dependencies
├── pyproject.toml              Local package and chat dependencies
├── desktop/                    Native macOS chat window and build script
├── config/
│   ├── portfolio.yaml          Holdings and optional purchase details
│   └── rules.yaml              Screening thresholds and market holidays
├── prompts/
│   └── news_analysis.md        Optional AI headline selection
├── src/
│   ├── __init__.py
│   ├── main.py                 Commands and report generation
│   ├── chatbot/                Shared add and remove assistant
│   ├── feeds.py                Market, financial and news data
│   ├── analysis.py             Valuation, risk checks and signals
│   ├── publish.py              Public report export
│   ├── server.py               Local refresh server
│   └── dashboard.html          Dashboard template
├── input/
│   ├── latest_analysis.json    Current snapshot with price history
│   ├── latest_report.md        Readable portfolio report
│   └── history/                Timestamped snapshots
├── output/
│   └── index.html              Interactive dashboard
├── logs/
│   └── mystockbro.log          Run history and errors
└── tests/
    ├── test_stock.py           Analysis checks
    ├── test_chatbot.py         Request and Git integration checks
    └── test_refresh.py         Quote and publishing checks
```

## Portfolio configuration

Each entry in `config/portfolio.yaml` identifies a holding by its NSE symbol, display name and sector. Company A and Company B use fictional symbols and example purchase details.

```yaml
- symbol: COMPANYA
  name: Company A
  sector: Banking
  bank: true
  quantity: 10
  cost: 800

- symbol: COMPANYB
  name: Company B
  sector: IT services
  quantity: 25
  cost: 450
```

Use a unique uppercase NSE symbol for each holding. Set `bank: true` to apply bank-specific checks. The optional fields `quantity` and `cost` enable position value and unrealised gain calculations. Cost is the average purchase price per share in INR.

## Stock analysis rules

The thresholds in `config/rules.yaml` determine each signal. Record highs and lows refer to the available price history.

| Signal | Default criteria |
|---|---|
| **Unavailable** | Required data is missing, stale or inconsistent. |
| **Avoid buying** | The price is within 5% of its record high, or the price-to-earnings ratio (P/E) is at least 20% above either comparison median. |
| **Review** | Financial concerns, flagged news or a daily fall of at least 5% warrant investigation. |
| **Invest** | Positive P/E is at least 15% below both comparison medians, revenue and profit are growing, return on equity is at least 10%, and no blocking risks or material updates remain. |
| **Get ready** | Watch for confirmation when the price is within 10% of its record or 52-week low, has fallen at least 20% from its high, or shows a P/E discount without meeting all Invest criteria. |
| **Hold** | No other rule applies. |

The record-high restriction takes priority over other signals once data checks pass. A low price alone cannot trigger **Invest**. For falling stocks, the report compares the move with the Nifty 50 and an available sector index. It flags uncertainty when the cause is unconfirmed.

## Fundamental analysis

| Area | Checks |
|---|---|
| Growth | Compare quarterly revenue and net profit with the same quarter a year earlier. Flag revenue declines of at least 10% or profit declines of at least 15%. |
| Valuation | Compare current P/E with the peer median and an estimated historical median from up to five fiscal year ends. The historical median requires at least three positive earnings observations with matching prices. |
| Profitability | Examine return on equity, return on capital employed and changes in operating margin. |
| Financial health | For non-banks, check debt relative to equity, operating cash flow and interest coverage. |
| Banking | Flag a net non-performing asset ratio above 2%. |

## News and announcement analysis

MyStock Dashboard screens the last seven days of headlines and recent filing summaries for events that could affect earnings, operations or governance. Examples include acquisitions, major contracts, earnings warnings and regulatory action.

The filter removes routine notices and repeated stories, then displays up to two updates with dates and source links. **All normal** means the checks found no material flag. **News unavailable** indicates missing or outdated coverage.

## Proposed dashboard layout

The dashboard opens with the portfolio summary and update time, followed by the Nifty 50 trend and counts of rising, flat and falling holdings. Signal filters, search and sorting appear above the holdings table.

| Company | Price | Day | 30-day trend | Signal | Key update |
|---|---:|---:|---|---|---|
| Company A | ₹850.00 | +0.80% | Rising | Hold | All normal |
| Company B | ₹420.00 | −1.20% | Falling | Get ready | Near 52-week low |

## Dashboard features

- Select **Refresh** to check for an update. The report time, market quote time and last check are shown separately in IST. A failed check keeps the previous view.
- The visible dashboard checks for updates every 30 seconds and when you return to the tab. On GitHub Pages, **Refresh** reads the newest completed report from the `stock-data` branch. To request fresh analysis, select **View analysis runs** and then **Run workflow** with repository write access. After the run succeeds, select **Refresh**.
- For on-demand updates on your Mac, run `mystockbro --serve`. Leave the terminal open. **Refresh** fetches new quotes and reruns the analysis. Headlines and statements use the existing cache. Press Ctrl+C to stop.
- Opening the HTML file directly lets **Refresh** reload the saved file.

- Filter holdings by signal or search by company name or symbol.
- Sort by daily gains, declines, company name or proximity to the record low.
- Scan colour-coded signals and 30-day price charts.
- Choose light or dark mode on desktop or mobile.
- Open the saved HTML dashboard offline without a web server.

## Individual stock view

Select a holding to see its price, daily change, signal and supporting explanation. If the signal changed, the previous signal appears alongside the current assessment.

Choose **1M**, **3M**, **6M**, **1Y**, **5Y** or **All** to change the chart period. Hover over or touch the chart to inspect a price and date. Below the chart, review record and 52-week ranges, quarterly growth, valuation comparisons, risk flags and linked updates.

## Technology stack

| Component | Technology |
|---|---|
| Application and command line | Python, argparse, Rich, prompt_toolkit |
| Desktop chat | SwiftUI and AppKit on macOS 14 or newer |
| Portfolio and rule configuration | YAML, PyYAML |
| Data retrieval and parsing | urllib, Beautiful Soup, ElementTree |
| Prices and market indices | Yahoo Finance |
| Financial statements and filings | Screener.in and linked BSE disclosures |
| News | Google News RSS |
| Reports and history | Markdown, JSON |
| Dashboard and charts | HTML, CSS, JavaScript, SVG |
| Optional local AI | Ollama |
| Automated tests | Python unittest |

## AI agent design

Python handles prompt routing, data validation, financial calculations and signal selection. The default news filter uses local rules.

When `MYSTOCKBRO_MODEL` identifies an available local Ollama model, the agent uses `prompts/news_analysis.md` to rank candidate headlines. The model can select existing headlines only. Risk flags retain priority, and Python applies the investment rules independently. If the model is unavailable, the local filter selects the updates.

## Prompt-based commands

**Chat with MyStock Dashboard**

Ask `Show my stocks`, `Is it done?` or `I can still see Company A` for read-only checks. The [chatbot guide](CHATBOT_README.md) explains the animated workflow, status messages and troubleshooting.

Open **MyStock Dashboard** in your Applications folder or run `mystockbro chat` in Terminal. Type a name, an NSE symbol, `Add Company A` or `Remove Company B`. Replace the example names with the stock you want. The chat looks up NSE equities and infrastructure investment trusts. It flags duplicates and missing holdings. If there are several matches, select the company or enter its number.

Check the name and symbol, then choose **Yes, add**, **Yes, remove** or **Cancel**. In Terminal, enter `yes` or `no` and use `exit` to quit. Only confirmed additions and removals change the portfolio.

**Confirmation runs the analysis, updates the local dashboard and pushes only `config/portfolio.yaml` to GitHub.** A public repository makes this file public. Removal also deletes the selected entry’s purchase details from the current file. Earlier Git commits and historical snapshots remain intact.

Keep `main` in sync with `origin/main` and save manual portfolio edits before starting. If analysis fails, the portfolio stays unchanged. If the push fails after a local commit, check `git status` before retrying. The chat checks the GitHub Actions run and published report for up to six minutes.

For a fresh checkout, run these commands inside `Stock_analysis` with Python 3.11 or newer.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/mystockbro chat
```

To install the desktop app on macOS 14 or newer with Xcode Command Line Tools, exit the terminal chat and run the following commands. The app uses this checkout and its Python environment. Rebuild it if you move the folder.

```sh
.venv/bin/python desktop/build.py
ditto "build/MyStock Dashboard.app" "$HOME/Applications/MyStock Dashboard.app"
open "$HOME/Applications/MyStock Dashboard.app"
```

**Other commands outside the chat**

Run a full portfolio analysis, save the reports and open the refreshed dashboard.

```sh
mystockbro "analyse the stocks listed and generate the report. Finally refresh the html"
```

Rebuild the dashboard from the saved snapshot without fetching new data.

```sh
mystockbro "refresh the html"
```

| Shortcut | Action |
|---|---|
| `mystockbro` | Run the full portfolio analysis. |
| `mystockbro --no-open` | Update the reports and dashboard without opening a browser. |
| `mystockbro --offline` | Rebuild the dashboard from saved data. |

## Historical tracking

Each successful analysis updates `input/latest_analysis.json` and `input/latest_report.md`. It also saves a timestamped JSON snapshot in `input/history/` using Indian Standard Time.

Historical snapshots retain prices, signals, explanations and financial results while omitting full chart series. The dashboard compares each holding with the previous run. An offline rebuild keeps the original timestamp and creates no new history entry.
