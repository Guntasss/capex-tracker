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

    def handle_starttag(self, tag, attrs):
        if tag in ("tr", "p", "div", "br"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "td":
            self.parts.append(" | ")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip(" |") for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


STATEMENT_HEADINGS = r"CONSOLIDATED (STATEMENTS? OF [A-Z ]+|BALANCE SHEETS)|NOTES TO CONSOLIDATED"


def find_statement(text: str, heading: str) -> str:
    """Cut one statement out of the filing text, from its heading to the next statement's heading.
    The heading also appears in the table of contents, so pick the occurrence followed by the most numbers."""
    starts = [m for m in re.finditer(heading, text)]
    if not starts:
        sys.exit(f"Couldn't find a heading matching '{heading}' in the filing.")
    start = max(starts, key=lambda m: len(re.findall(r"\d{1,3},\d{3}", text[m.start():m.start() + 5000])))
    # Stop at the next different statement heading (a "(Continued)" page repeats the same heading, so skip it).
    for nxt in re.finditer(STATEMENT_HEADINGS, text[start.end():]):
        if nxt.group(0).strip() != start.group(0).strip():
            return text[start.start():start.end() + min(nxt.start(), 15000)]
    return text[start.start():start.start() + 15000]


def statements_for(filing_path: str) -> str:
    text = html_to_text(Path(filing_path).read_text(errors="ignore"))
    # Companies name the income statement differently: "...OF INCOME", "...OF OPERATIONS", "...OF EARNINGS".
    income = find_statement(text, r"CONSOLIDATED STATEMENTS? OF (INCOME|OPERATIONS|EARNINGS)\b")
    cash_flow = find_statement(text, r"CONSOLIDATED STATEMENTS? OF CASH FLOWS")
    return f"=== INCOME STATEMENT ===\n{income}\n\n=== CASH FLOW STATEMENT ===\n{cash_flow}"


# ---------- 2. Ask Claude for the figures as JSON, with a source for each ----------

class Figure(BaseModel):
    value_usd_millions: float
    statement: str   # "Income statement", "Cash flow statement", or "Computed"
    line_item: str   # the row label exactly as written in the filing, or the formula used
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
- Capital expenditure is the purchases of property and equipment line in investing activities. Report it as a positive number even if shown in parentheses.
- Depreciation and amortization comes from the operating activities section of the cash flow statement.
- Free cash flow = operating cash flow - capital expenditure. Set statement to "Computed" and line_item to the formula with the two numbers.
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

    matches, total = 0, 0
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
            expected = truth.get(name)
            got = figure["value_usd_millions"] * 1_000_000
            if expected is None:
                print(f"  {name:32} {figure['value_usd_millions']:>12,.0f}   no XBRL value to compare")
                continue
            ok = abs(got - expected) < 500_000  # the filing rounds to the nearest million
            matches += ok
            total += 1
            print(f"  {name:32} {figure['value_usd_millions']:>12,.0f}  XBRL {expected / 1e6:>12,.0f}  "
                  f"{'OK' if ok else 'MISMATCH'}   [{figure['line_item']}]")

        results.append({"filing": filing, "extraction": extraction.model_dump()})

    (DATA / f"{ticker}-results.json").write_text(json.dumps(results, indent=2))

    cost = sum(tokens[k] / 1_000_000 * PRICE_PER_MTOK[k] for k in tokens)
    print(f"\nAccuracy: {matches}/{total} = {100 * matches / total:.1f}%" if total else "\nNothing to compare.")
    print(f"API cost: ${cost:.4f} ({tokens['input']:,} input + {tokens['output']:,} output tokens)")
    print(f"Full JSON with sources saved to {DATA / f'{ticker}-results.json'}")


if __name__ == "__main__":
    main()
