"""Streamlit app showing the saved extraction results and red flags.
It reads only the small saved files in data/ (results, answer key, red flags): no API key, no API calls, no raw filings.
Run: streamlit run app.py"""

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DATA = Path(__file__).parent / "data"

TICKERS = ["META", "AMZN", "MSFT", "JPM"]
NAMES = {"META": "Meta Platforms", "AMZN": "Amazon", "MSFT": "Microsoft", "JPM": "JPMorgan Chase"}
LABELS = {
    "revenue": "Revenue", "operating_income": "Operating income", "net_income": "Net income",
    "capital_expenditure": "Capital expenditure", "depreciation_and_amortization": "Depreciation & amortization",
    "operating_cash_flow": "Operating cash flow", "free_cash_flow": "Free cash flow",
}
# Costs printed by the last runs on 2026-12-20, used until a re-run saves them to data/ (extract.py and redflags.py now do).
RECORDED_COSTS = {"META": 0.0477, "AMZN": 0.0466, "MSFT": 0.0460, "JPM": 0.0509, "redflags": 0.1620}
GITHUB_URL = "https://github.com/YOUR-GITHUB-USERNAME/capex-tracker"  # placeholder: replace after pushing to GitHub
FLAGS = ["Server useful-life change", "Capex grew faster than revenue", "FCF fell while net income rose"]
ACCENT, GREY = "#2F5D8A", "#B8C2CC"


# ---------- Load saved results and score them against the saved XBRL answer key (same rules as extract.py) ----------

@st.cache_data
def load_company(ticker: str) -> list[dict]:
    results = json.loads((DATA / f"{ticker}-results.json").read_text())
    rows = []
    for r in results:
        filing, extraction, truth = r["filing"], r["extraction"], r["xbrl_usd"]
        for name, label in LABELS.items():
            fig, expected = extraction[name], truth.get(name)
            value = fig["value_usd_millions"]
            if expected is None and value is not None:
                status = "Unverified"
            elif expected is None:
                status = "Match (both not reported)"
            elif value is not None and abs(value * 1e6 - expected) < 500_000:
                status = "Match"
            else:
                status = "Mismatch"
            rows.append({
                "Fiscal year": "FY" + filing["period_end"][:4],
                "Figure": label,
                "Claude ($M)": "not reported" if value is None else f"{value:,.0f}",
                "XBRL ($M)": "none" if expected is None else f"{expected / 1e6:,.0f}",
                "Result": status,
                "Source": f"{fig['statement']}: {fig['line_item']} ({fig['period']})",
                "Filing": filing["url"],
            })
    return rows


@st.cache_data
def load_redflags() -> dict:
    path = DATA / "redflags.json"
    return json.loads(path.read_text()) if path.exists() else {"table": []}


def cost(name: str) -> float:
    path = DATA / ("redflags.json" if name == "redflags" else f"{name}-cost.json")
    if path.exists():
        saved = json.loads(path.read_text())
        saved = saved.get("cost", saved) if name == "redflags" else saved
        if "usd" in saved:
            return saved["usd"]
    return RECORDED_COSTS[name]


def growth_rates() -> pd.DataFrame:
    """Capex and revenue growth as calculated by the capex_vs_revenue tool in redflags.py (not recomputed here)."""
    rows = []
    for ticker, d in load_redflags().get("details", {}).items():
        for call in d.get("tool_calls", []):
            if call["tool"] == "capex_vs_revenue" and call["result"].get("capex_growth_pct") is not None:
                rows.append({"Company": ticker, "Measure": "Capex growth", "Growth (%)": call["result"]["capex_growth_pct"]})
                rows.append({"Company": ticker, "Measure": "Revenue growth", "Growth (%)": call["result"]["revenue_growth_pct"]})
    return pd.DataFrame(rows)


def flag_grid() -> pd.DataFrame:
    """One row per company, one column per flag. Amazon has two server-life rows (two changes); either one counts."""
    grid = {t: {} for t in TICKERS}
    for r in load_redflags()["table"]:
        cell = grid[r["company"]].get(r["flag"])
        grid[r["company"]][r["flag"]] = "yes" if "yes" in (cell, r["triggered"]) else r["triggered"]
    return pd.DataFrame.from_dict(grid, orient="index")[FLAGS].rename_axis("Company")


def shade(value: str) -> str:
    colours = {"yes": "#F2E4CC", "no": "#E3EDE6", "not applicable": "#EEEFF1"}  # muted amber / green / grey
    return f"background-color: {colours.get(value, 'white')}; color: #1F2933"


# ---------- Pages ----------

def overview():
    rates = growth_rates()
    capex = rates[rates["Measure"] == "Capex growth"].set_index("Company")["Growth (%)"]
    revenue = rates[rates["Measure"] == "Revenue growth"].set_index("Company")["Growth (%)"]
    multiple = capex / revenue
    st.markdown(
        f"#### In their latest fiscal year, Meta, Amazon and Microsoft grew capital expenditure about "
        f"{multiple.min():.0f} to {multiple.max():.0f} times as fast as revenue "
        f"({capex.min():.0f}–{capex.max():.0f}% vs {revenue.min():.0f}–{revenue.max():.0f}%)."
    )

    chart = (
        alt.Chart(rates)
        .mark_bar()
        .encode(
            x=alt.X("Company:N", title=None, sort=["META", "AMZN", "MSFT"], axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("Measure:N", sort=["Capex growth", "Revenue growth"]),
            y=alt.Y("Growth (%):Q", title="Year-over-year growth (%)"),
            color=alt.Color("Measure:N", scale=alt.Scale(domain=["Capex growth", "Revenue growth"], range=[ACCENT, GREY]),
                            legend=alt.Legend(title=None, orient="top")),
            tooltip=["Company", "Measure", alt.Tooltip("Growth (%):Q", format=".1f")],
        )
        .properties(height=320)
    )
    labels = chart.mark_text(dy=-8, fontSize=12, color="#1F2933").encode(text=alt.Text("Growth (%):Q", format=".0f"))
    st.altair_chart(chart + labels, width="stretch")
    st.caption("Growth is the latest fiscal year against the one before, from the cash flow and income statements. "
               "JPMorgan is left out: as a bank it reports no capex line.")

    rows = [r for t in TICKERS for r in load_company(t)]
    checked = [r for r in rows if r["Result"] != "Unverified"]
    matched = sum(r["Result"].startswith("Match") for r in checked)
    per_company = (sum(cost(t) for t in TICKERS) + cost("redflags")) / len(TICKERS)

    c1, c2, c3 = st.columns(3)
    c1.metric("Companies tested", len(TICKERS))
    c2.metric("Extraction accuracy", f"{matched}/{len(checked)}", "figures matched the SEC's XBRL data", delta_color="off")
    c3.metric("Claude API cost per company", f"${per_company:.2f}", "2 years of figures + red flags", delta_color="off")
    unverified = len(rows) - len(checked)
    st.caption(f"{unverified} figures had no XBRL value to check against (Microsoft's D&A uses a company-specific tag) "
               "and are left out of the accuracy figure. Free cash flow is operating cash flow minus capex, "
               "checked against the same calculation on XBRL data.")

    st.subheader("Red flags")
    st.dataframe(flag_grid().style.map(shade), width="stretch")
    st.caption("Server useful-life change: did the company change how long it assumes servers last (which changes "
               "depreciation and profit)? See Company view for the quoted evidence.")

    st.subheader("How it works")
    st.markdown(
        "1. **Download** the two most recent 10-K filings and the XBRL data from SEC EDGAR.\n"
        "2. **Claude extracts** seven figures from the income and cash flow statements, citing the line and column for each.\n"
        "3. **Python checks** every figure against the XBRL data and computes the red flags (Claude calls Python "
        "functions for the arithmetic).\n"
        "4. **Results are shown** here, from saved files: this page makes no API calls."
    )
    st.markdown("**Limitations:** two fiscal years and four companies so far, and the red flags have no answer key: "
                "they are checked by hand against the quoted text.")


def company_view():
    ticker = st.selectbox("Company", TICKERS, format_func=lambda t: f"{t} ({NAMES[t]})")
    st.subheader(NAMES[ticker])

    st.subheader("Extracted figures vs XBRL answer key")
    df = pd.DataFrame(load_company(ticker))
    st.dataframe(df.drop(columns="Filing"), hide_index=True, width="stretch")
    for year, url in df.groupby("Fiscal year")["Filing"].first().items():
        st.caption(f"{year} 10-K: {url}")

    st.subheader("Red flags")
    flags = [r for r in load_redflags()["table"] if r["company"] == ticker]
    if not flags:
        st.info("No red-flag results saved. Run redflags.py first.")
    for r in flags:
        st.markdown(f"**{r['flag']}**: {r['triggered']}")
        st.write(r["numbers"])
        if r["quote"] != "-":
            st.markdown(f"> {r['quote']}")
            note = ""
            if r["quote_found"] is True:
                note = " · quote found word for word in the filing"
            elif r["quote_found"] is False:
                note = " · quote NOT found word for word: check by hand"
            st.caption(f"Source: {r['source']}{note}")
        st.divider()


TEST_CASES = [
    {
        "company": "Meta (META)",
        "hard": "Nothing unusual: standard headings, newest year in the first column, standard XBRL tags. Used as the baseline.",
        "result": "14 of 14 figures matched, on the first run and again after every later code change.",
        "fixed": "Nothing for extraction. Red flags: server-life quotes were checked word for word; the old useful life "
                 "isn't stated in the filing, so it now shows as \"not stated\".",
    },
    {
        "company": "Amazon (AMZN)",
        "hard": "Oldest year in the first column (the opposite of Meta), the income statement is called "
                "\"Statements of Operations\", and the D&A line has a very long label. Capex sits next to a separate "
                "\"proceeds and incentives\" line that shouldn't be subtracted.",
        "result": "14 of 14. Claude read the year headings and took the right-hand 2025 column.",
        "fixed": "Code failure: the statement finder only knew \"Statements of Income\"; it now accepts other names. "
                 "Red flags: a page break split the paragraph with the 2024 profit impact, so Claude never saw the "
                 "numbers and said \"not disclosed\". Paragraphs are now rejoined across page breaks.",
    },
    {
        "company": "Microsoft (MSFT)",
        "hard": "Fiscal year ends in June; headings are \"INCOME STATEMENTS\" with no \"Consolidated\"; each table row "
                "was spread over several lines in the HTML; D&A is tagged with a Microsoft-only XBRL tag that SEC's "
                "company facts leave out.",
        "result": "12 of 12 checked figures matched. The 2 D&A figures can't be checked against XBRL; they match the "
                  "filing when checked by hand.",
        "fixed": "Code failures: the heading finder missed Microsoft's headings, and the text converter kept line "
                 "breaks from the HTML source. Both fixed. Page footers (\"Item 8\") were overwriting section labels "
                 "in the red-flag excerpts; now skipped.",
    },
    {
        "company": "JPMorgan Chase (JPM)",
        "hard": "A bank: no operating income and no capex line, negative operating cash flow, lower-case headings, "
                "and extra parent-company-only statements in the same filing.",
        "result": "14 of 14. Claude answered \"not reported\" for operating income, capex and free cash flow in both "
                  "years (6 answers), and did not substitute pre-tax income. On the 8 figures JPMorgan does report, "
                  "8 of 8 matched. The capex red flags are \"not applicable\".",
        "fixed": "Added \"not reported\" answers and scoring for them; the finder now prefers \"Consolidated\" "
                 "statements. Code failure: JPMorgan files so often that its 2024 10-K wasn't in SEC's recent-filings "
                 "list; the downloader now reads older pages too.",
    },
]


def test_cases():
    st.subheader("Test cases")
    st.write("Each company was chosen to break something the previous one didn't. Every failure so far was in our "
             "own code for finding and cleaning the text, not in Claude's reading of it.")
    table = pd.DataFrame(TEST_CASES).rename(columns={
        "company": "Company", "hard": "What made it hard", "result": "Result", "fixed": "What we fixed"})
    st.table(table.set_index("Company"))
    with st.container(border=True):
        st.markdown("**What broke: the page-break bug.** Amazon's 2024 10-K splits the paragraph about its server "
                    "useful-life change across a page break, with the page number and header in between. The red-flag "
                    "check only saw the first half, so Claude said the profit impact was \"not disclosed\", which was "
                    "wrong: the $2.5 billion figure was on the next page. The fix rejoins paragraphs across page "
                    "breaks before Claude sees them.")


def footer():
    st.divider()
    st.caption(f"Built by Guntas Singh · INSEAD MBA '27 · Built with Claude Code and Claude Opus 5.5 · "
               f"Data from public SEC filings · Not investment advice · [GitHub]({GITHUB_URL})")


st.set_page_config(page_title="AI Capex Tracker", layout="wide")
page = st.sidebar.radio("Page", ["Overview", "Company view", "Test cases"])
st.title("AI Capex Tracker")
st.markdown("Reading Big Tech's 10-K filings with Claude: extraction, accuracy checks and red flags")
{"Overview": overview, "Company view": company_view, "Test cases": test_cases}[page]()
footer()
