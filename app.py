"""Local Streamlit app showing the saved extraction results and red flags. Makes no API calls.
Run: streamlit run app.py"""

import json

import pandas as pd
import streamlit as st

from extract import DATA, XBRL_CONCEPTS, xbrl_value

TICKERS = ["META", "AMZN", "MSFT", "JPM"]
NAMES = {"META": "Meta Platforms", "AMZN": "Amazon", "MSFT": "Microsoft", "JPM": "JPMorgan Chase"}
LABELS = {
    "revenue": "Revenue", "operating_income": "Operating income", "net_income": "Net income",
    "capital_expenditure": "Capital expenditure", "depreciation_and_amortization": "Depreciation & amortization",
    "operating_cash_flow": "Operating cash flow", "free_cash_flow": "Free cash flow",
}
# Costs printed by the last runs on 2026-12-20, used until a re-run saves them to data/ (extract.py and redflags.py now do).
RECORDED_COSTS = {"META": 0.0477, "AMZN": 0.0466, "MSFT": 0.0460, "JPM": 0.0509, "redflags": 0.1620}


# ---------- Load saved results and score them against XBRL (same rules as extract.py) ----------

@st.cache_data
def load_company(ticker: str) -> list[dict]:
    results = json.loads((DATA / f"{ticker}-results.json").read_text())
    facts = json.loads((DATA / f"{ticker}-companyfacts.json").read_text())
    rows = []
    for r in results:
        filing, extraction = r["filing"], r["extraction"]
        truth = {k: xbrl_value(facts, c, filing["accession"], filing["period_end"]) for k, c in XBRL_CONCEPTS.items()}
        if truth["operating_cash_flow"] is not None and truth["capital_expenditure"] is not None:
            truth["free_cash_flow"] = truth["operating_cash_flow"] - truth["capital_expenditure"]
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


# ---------- Pages ----------

def overview():
    st.title("10-K financial data extractor")
    st.write(
        "This tool downloads a company's two most recent 10-K annual reports from SEC EDGAR, cuts out the income "
        "statement and cash flow statement, and asks Claude Opus 5.5 to extract seven figures with a source for each. "
        "Every figure is checked against the company's own XBRL data filed with the SEC. It then checks three red "
        "flags: a change in how long servers are assumed to last, capex growing faster than revenue, and free cash "
        "flow falling while net income rises. The calculations are done by Python, not by the model."
    )
    rows = [r for t in TICKERS for r in load_company(t)]
    checked = [r for r in rows if r["Result"] != "Unverified"]
    matched = sum(r["Result"].startswith("Match") for r in checked)
    per_company = (sum(cost(t) for t in TICKERS) + cost("redflags")) / len(TICKERS)

    c1, c2, c3 = st.columns(3)
    c1.metric("Companies tested", len(TICKERS))
    c2.metric("Extraction accuracy", f"{100 * matched / len(checked):.0f}%", f"{matched} of {len(checked)} checked figures",
              delta_color="off")
    c3.metric("Average cost per company report", f"${per_company:.2f}", "2 years of figures + red flags", delta_color="off")
    unverified = len(rows) - len(checked)
    st.caption(f"{unverified} figures had no XBRL value to check against (Microsoft's D&A uses a company-specific tag) "
               "and are left out of the accuracy figure. Free cash flow is operating cash flow minus capex, "
               "checked against the same calculation on XBRL data.")


def company_view():
    ticker = st.selectbox("Company", TICKERS, format_func=lambda t: f"{t} ({NAMES[t]})")
    st.header(NAMES[ticker])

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
    st.title("Test cases")
    st.write("Each company was chosen to break something the previous one didn't. Every failure so far was in our "
             "own code for finding and cleaning the text, not in Claude's reading of it.")
    for case in TEST_CASES:
        st.subheader(case["company"])
        st.markdown(f"**What made it hard:** {case['hard']}")
        st.markdown(f"**Result:** {case['result']}")
        st.markdown(f"**What we fixed:** {case['fixed']}")


st.set_page_config(page_title="10-K extractor", layout="wide")
page = st.sidebar.radio("Page", ["Overview", "Company view", "Test cases"])
{"Overview": overview, "Company view": company_view, "Test cases": test_cases}[page]()
