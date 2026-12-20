# capex-tracker

A small Python tool that reads SEC 10-K annual reports with Claude Opus 5.5, extracts key financial figures with a source for each, checks every figure against the company's own XBRL data, and flags three capex red flags.

## What it does

1. **Download** (`download.py`): a company's two most recent 10-Ks and its XBRL "company facts" from SEC EDGAR.
2. **Extract** (`extract.py`): cuts out only the income statement and cash flow statement and asks Claude for revenue, operating income, net income, capital expenditure, depreciation and amortization, operating cash flow and free cash flow, as JSON, each with the line label and column it came from. Every figure is then scored against XBRL.
3. **Red flags** (`redflags.py`):
   - **Server useful-life change:** Claude reads every "useful life" paragraph and quotes the exact sentence. Python checks that the quote appears word for word in the filing.
   - **Capex grew faster than revenue**, and **free cash flow fell while net income rose:** calculated by Python functions that Claude calls as tools, never in the model's head.
4. **App** (`app.py`): a Streamlit app that shows the saved results. No API key needed.
5. **Claude skill** (`skill/capex-red-flags/`): the same red-flag checks for the Claude app, so an analyst can upload a 10-K and get the table with no code.

## Results

| Company | Extraction vs XBRL | Server life change | Capex growth vs revenue growth | FCF fell while net income rose |
|---|---|---|---|---|
| Meta (FY2025) | 14/14 | Yes: extended to 5.5 years (+$2.59B net income) | Yes: +87.1% vs +22.2% | No: both fell |
| Amazon (FY2025) | 14/14 | Yes, twice: 5→6 years (2024), 6→5 years for some servers (2025) | Yes: +58.8% vs +12.4% | Yes: FCF −$25.2B, net income +$18.4B |
| Microsoft (FY2026) | 12/12, plus 2 unverifiable | No | Yes: +79.6% vs +17.8% | Yes: FCF −$4.6B, net income +$31.9B |
| JPMorgan (FY2025) | 14/14 | No | Not applicable (bank) | Not applicable (bank) |

- **Accuracy: 54 of 54 checked figures (100%).** Microsoft's 2 D&A figures use a company-specific XBRL tag that SEC's company facts leave out, so they can't be checked automatically. They match the filing when checked by hand.
- **Claude API cost: about $0.09 per company**, covering two years of extraction (about $0.05) plus the red-flag checks (about $0.04).
- Free cash flow here is operating cash flow minus capex. Companies' own definitions can differ.

## Test cases and what broke

Each company was picked to break something the previous one didn't. Every failure was in our own code for finding and cleaning text, not in Claude's reading of it.

- **Meta:** the baseline, with standard headings and labels. Nothing broke.
- **Amazon:** the oldest year comes first and the labels are long. Claude read the year headings correctly. *Broke:* the statement finder only knew "Statements of Income" (Amazon says "Operations"). A page break also split the paragraph with a profit impact, so Claude never saw the numbers. Both fixed.
- **Microsoft:** the year ends in June, the headings have no "Consolidated", and each table row was spread over several lines in the HTML. *Broke:* the heading finder and the text converter. Page footers also overwrote section labels. All fixed.
- **JPMorgan:** a bank with no operating income or capex, negative operating cash flow, and extra parent-company statements. Claude answered "not reported" 6 times instead of substituting pre-tax income. *Broke:* its 2024 10-K wasn't in SEC's recent-filings list, so the downloader now reads older pages too.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # just the app
streamlit run app.py --server.address localhost  # shows saved results, no API key needed
```

To re-run the pipeline, install `pip install -r requirements-pipeline.txt`, put `ANTHROPIC_API_KEY=...` and `SEC_USER_AGENT=your-app your-email` in a `.env` file, then:

```bash
python download.py META    # free; META, AMZN, MSFT or JPM
python extract.py META     # about $0.05
python redflags.py META AMZN MSFT JPM
```

Raw filings aren't stored in this repo. Only the small results files in `data/` are kept.

## Built with

Built with [Claude Code](https://claude.com/claude-code) and Claude Opus 5.5. Claude Opus 5.5 is also the model the tool calls.
