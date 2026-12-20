"""Send the income statement and cash flow statement from each 10-K to Claude, extract key figures,
check them against SEC's XBRL data, and print accuracy and API cost."""

import json
import re
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

MODEL = "claude-opus-5-5"
PRICE_PER_MTOK = {"input": 4.00, "output": 20.00}  # Claude Opus 5.5, USD
DATA = Path("data")


# ---------- 1. Turn the 10-K HTML into plain text and cut out the two statements ----------

class TextExtractor(HTMLParser):
    """Keeps the text of an HTML page, with one line per table row and ' | ' between cells."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.in_cell = 0  # inside a table cell, line breaks are ignored so each row stays on one line

    def handle_starttag(self, tag, attrs):
        if tag in ("td", "th"):
            self.in_cell += 1
        elif tag == "tr" or (tag in ("p", "div", "br") and not self.in_cell):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.in_cell = max(0, self.in_cell - 1)
            self.parts.append(" | ")

    def handle_data(self, data):
        self.parts.append(re.sub(r"\s+", " ", data))  # like a browser, treat line breaks in the HTML source as spaces


def html_to_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip(" |") for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


# Headings are matched as whole lines, in any letter case, so sentences that merely mention a statement don't count.
FLAGS = re.IGNORECASE | re.MULTILINE
# Any statement heading: "Consolidated Statements of ...", "Balance Sheets", Microsoft-style "... STATEMENTS", or the notes.
STATEMENT_HEADINGS = (r"^(consolidated )?(statements? of [a-z ,’'()]+|balance sheets?|[a-z ’'()]*statements"
                      r"|notes to (the )?consolidated financial statements)$")


def find_statement(text: str, headings: str) -> str:
    """Cut one statement out of the filing text, from its heading to the next statement's heading.
    Prefer a "Consolidated" heading (a bank's 10-K also has smaller parent-company-only statements).
    The heading also appears in the table of contents, so pick the occurrence followed by the most numbers."""
    starts = list(re.finditer(rf"^consolidated ({headings})$", text, FLAGS)) or list(re.finditer(rf"^({headings})$", text, FLAGS))
    if not starts:
        sys.exit(f"Couldn't find a heading matching '{headings}' in the filing.")
    start = max(starts, key=lambda m: len(re.findall(r"\d{1,3},\d{3}", text[m.start():m.start() + 5000])))
    # Stop at the next different statement heading (a "(Continued)" page repeats the same heading, so skip it).
    for nxt in re.finditer(STATEMENT_HEADINGS, text[start.end():], FLAGS):
        if nxt.group(0).strip().lower() != start.group(0).strip().lower():
            return text[start.start():start.end() + min(nxt.start(), 15000)]
    return text[start.start():start.start() + 15000]


def statements_for(filing_path: str) -> str:
    text = html_to_text(Path(filing_path).read_text(errors="ignore"))
    # Companies name the statements differently: "Statements of Income/Operations/Earnings" or "Income Statements".
    income = find_statement(text, r"statements? of (income|operations|earnings)|income statements")
    cash_flow = find_statement(text, r"statements? of cash flows|cash flows statements")
    return f"=== INCOME STATEMENT ===\n{income}\n\n=== CASH FLOW STATEMENT ===\n{cash_flow}"


# ---------- 2. Ask Claude for the figures as JSON, with a source for each ----------

class Figure(BaseModel):
    value_usd_millions: float | None  # None when the filing doesn't report this figure
    statement: str   # "Income statement", "Cash flow statement", "Computed", or "Not reported"
    line_item: str   # the row label exactly as written, the formula used, or why it isn't reported
    period: str      # the column the number came from, e.g. "Year Ended December 31, 2025"


class Extraction(BaseModel):
    fiscal_year_end: str  # YYYY-MM-DD
    revenue: Figure
    operating_income: Figure
    net_income: Figure
    capital_expenditure: Figure
    depreciation_and_amortization: Figure
    operating_cash_flow: Figure
    free_cash_flow: Figure


SYSTEM = """You extract figures from 10-K financial statements. Use only the text provided.
Rules:
- Use the most recent fiscal year column. Report values in millions of US dollars, as stated in the filing.
- Keep the sign as reported: a figure shown in parentheses is negative (the one exception is capital expenditure, below).
- If the statements don't report a figure, set value_usd_millions to null, statement to "Not reported" and line_item to a short reason. Don't substitute a different line (for example, don't use pre-tax income as operating income).
- Capital expenditure is the purchases of property and equipment line in investing activities. Report it as a positive number even if shown in parentheses.
- Depreciation and amortization comes from the operating activities section of the cash flow statement.
- Free cash flow = operating cash flow - capital expenditure. Set statement to "Computed" and line_item to the formula with the two numbers. If either is not reported, free cash flow is not reported either.
- For every other figure, line_item must be the row label exactly as written, and period the column heading."""


def extract(client: anthropic.Anthropic, statements: str):
    response = client.messages.parse(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "medium"},
        system=SYSTEM,
        messages=[{"role": "user", "content": statements}],
        output_format=Extraction,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        sys.exit(f"Claude didn't return the figures (stop reason: {response.stop_reason}).")
    return response.parsed_output, response.usage


# ---------- 3. Look up the same figures in the XBRL company facts ----------

XBRL_CONCEPTS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "capital_expenditure": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "depreciation_and_amortization": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                                      "DepreciationAmortizationAndAccretionNet"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
}


def xbrl_value(facts: dict, concepts: list[str], accession: str, period_end: str):
    """The full-year value for period_end, preferring the one reported in this filing."""
    for concept in concepts:
        entries = facts["facts"]["us-gaap"].get(concept, {}).get("units", {}).get("USD", [])
        full_year = [e for e in entries if e.get("end") == period_end and "start" in e
                     and 350 <= (date.fromisoformat(e["end"]) - date.fromisoformat(e["start"])).days <= 380]
        for e in sorted(full_year, key=lambda e: e.get("accn") != accession):
            return e["val"]
    return None


# ---------- Run ----------

def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python extract.py TICKER   (run download.py TICKER first)")
    ticker = sys.argv[1].upper()
    load_dotenv()
    filings = json.loads((DATA / f"{ticker}-filings.json").read_text())
    facts = json.loads((DATA / f"{ticker}-companyfacts.json").read_text())
    client = anthropic.Anthropic()

    matches, total, unverified = 0, 0, 0
    tokens = {"input": 0, "output": 0}
    results = []

    for filing in filings:
        print(f"\n{ticker} 10-K for fiscal year ending {filing['period_end']}")
        extraction, usage = extract(client, statements_for(filing["file"]))
        tokens["input"] += usage.input_tokens
        tokens["output"] += usage.output_tokens

        truth = {k: xbrl_value(facts, c, filing["accession"], filing["period_end"])
                 for k, c in XBRL_CONCEPTS.items()}
        if truth["operating_cash_flow"] is not None and truth["capital_expenditure"] is not None:
            truth["free_cash_flow"] = truth["operating_cash_flow"] - truth["capital_expenditure"]

        for name, figure in extraction.model_dump().items():
            if name == "fiscal_year_end":
                continue
            expected, value = truth.get(name), figure["value_usd_millions"]
            shown = "not reported" if value is None else f"{value:,.0f}"
            if expected is None and value is not None:
                # e.g. a company-specific XBRL tag that SEC's company facts leave out: nothing to check against
                unverified += 1
                print(f"  {name:32} {shown:>12}  XBRL {'none':>12}  UNVERIFIED [{figure['line_item']}]")
                continue
            if expected is None:
                ok = True  # both say the figure isn't reported
            else:
                ok = value is not None and abs(value * 1_000_000 - expected) < 500_000  # filings round to $1M
            matches += ok
            total += 1
            xbrl = "none" if expected is None else f"{expected / 1e6:,.0f}"
            print(f"  {name:32} {shown:>12}  XBRL {xbrl:>12}  {'OK' if ok else 'MISMATCH':10} [{figure['line_item']}]")

        results.append({"filing": filing, "extraction": extraction.model_dump(), "xbrl_usd": truth})  # answer key, for the app

    (DATA / f"{ticker}-results.json").write_text(json.dumps(results, indent=2))

    cost = sum(tokens[k] / 1_000_000 * PRICE_PER_MTOK[k] for k in tokens)
    print(f"\nAccuracy: {matches}/{total} = {100 * matches / total:.1f}%" if total else "\nNothing to compare.")
    if unverified:
        print(f"Unverified (no XBRL value to compare): {unverified}")
    print(f"API cost: ${cost:.4f} ({tokens['input']:,} input + {tokens['output']:,} output tokens)")
    print(f"Full JSON with sources saved to {DATA / f'{ticker}-results.json'}")
    (DATA / f"{ticker}-cost.json").write_text(json.dumps({"usd": round(cost, 4), **tokens}))  # for the app


if __name__ == "__main__":
    main()
