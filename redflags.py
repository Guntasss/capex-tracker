"""Red-flag checks on the downloaded 10-Ks: server useful-life changes, capex growing faster than revenue,
and free cash flow falling while net income rises. Run extract.py for each company first.
Usage: python redflags.py META AMZN MSFT JPM"""

import json
import re
import sys
from pathlib import Path

import anthropic
from anthropic import beta_tool
from dotenv import load_dotenv
from pydantic import BaseModel

from extract import DATA, MODEL, PRICE_PER_MTOK, html_to_text

tokens = {"input": 0, "output": 0}


def add_usage(usage):
    tokens["input"] += usage.input_tokens
    tokens["output"] += usage.output_tokens


def normalise(text: str) -> str:
    """Ignore differences in spacing and curly vs straight quotes when checking a quote."""
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


# ---------- Flag 1: server useful-life change (Claude reads the policy text) ----------

SECTION = re.compile(r"^(item \d+[a-z]?\b.*[a-z]{3}.*|note \d+\b.*)$", re.IGNORECASE)  # skips bare "Item 8" page footers


def useful_life_excerpts(filing: dict) -> list[dict]:
    """Every paragraph in the 10-K that mentions useful life/lives, labelled with the section it sits in."""
    lines = html_to_text(Path(filing["file"]).read_text(errors="ignore")).splitlines()
    year = "FY" + filing["period_end"][:4]
    excerpts, section = [], "start of filing"
    for i, line in enumerate(lines):
        if SECTION.match(line) and len(line) < 120:
            section = line
        elif re.search(r"useful li(fe|ves)", line, re.IGNORECASE):
            excerpts.append({"source": f"{year} 10-K, {section}", "text": rejoin_page_break(line, lines[i + 1:i + 6])})
    return excerpts


def rejoin_page_break(paragraph: str, following: list[str]) -> str:
    """A paragraph cut by a page break stops mid-sentence; skip the page number and header lines and add the rest."""
    if " | " in paragraph:
        return paragraph  # a table row, not a sentence
    for line in following:
        if paragraph.rstrip().endswith((".", ":", ";", ".”", '."', ")")):
            break
        if re.fullmatch(r"\d{1,3}|table of contents|.{0,40}(inc\.|corporation|& co\.).{0,30}", line, re.IGNORECASE):
            continue  # page number, "Table of Contents", or the company-name page header
        paragraph += " " + line
    return paragraph


class LifeChange(BaseModel):
    assets: str                          # which assets, e.g. "most servers and network assets"
    old_useful_life: str | None
    new_useful_life: str
    effective_date: str | None
    disclosed_profit_impact: str | None  # as the company states it, or None if not disclosed
    quote: str                           # one sentence copied exactly from an excerpt
    source: str                          # the excerpt's source label, copied exactly


class ServerLifeResult(BaseModel):
    changed: bool
    changes: list[LifeChange]            # most recent first; empty if no change
    no_change_quote: str | None          # if no change: the sentence stating the current useful lives
    no_change_source: str | None


SERVER_LIFE_PROMPT = """Below are excerpts from a company's two most recent 10-K filings: every paragraph that mentions useful lives.
Did the company change the estimated useful life of servers or network equipment (including computer equipment) in the periods these filings cover?
- List each change, most recent first. Give the old and new useful life as stated, the effective date, and any profit impact the company discloses (amounts as written, e.g. "increased net income by $2.9 billion"). Use null if not disclosed.
- quote must be one sentence copied exactly, word for word, from an excerpt. source must be that excerpt's source label, copied exactly.
- If there was no change, set changed to false and quote the sentence that states the current useful lives for servers or computer equipment, if there is one.
Use only the excerpts."""


def check_server_life(client: anthropic.Anthropic, filings: list[dict]) -> tuple[ServerLifeResult, list[dict]]:
    excerpts = [e for f in filings for e in useful_life_excerpts(f)]
    text = "\n\n".join(f"[{e['source']}]\n{e['text']}" for e in excerpts)
    response = client.messages.parse(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "medium"},
        system=SERVER_LIFE_PROMPT,
        messages=[{"role": "user", "content": text}],
        output_format=ServerLifeResult,
    )
    add_usage(response.usage)
    if response.stop_reason == "refusal" or response.parsed_output is None:
        sys.exit(f"Claude didn't answer the server-life question (stop reason: {response.stop_reason}).")
    return response.parsed_output, excerpts


def quote_found(quote: str | None, excerpts: list[dict]) -> bool:
    return bool(quote) and any(normalise(quote) in normalise(e["text"]) for e in excerpts)


# ---------- Flags 2 and 3: Python does the maths, Claude calls the functions as tools ----------

tool_calls = []  # every tool call Claude makes, with its inputs and result


@beta_tool
def capex_vs_revenue(capex_current: float, capex_prior: float, revenue_current: float, revenue_prior: float) -> str:
    """Check whether capital expenditure grew faster than revenue year over year.

    Args:
        capex_current: Capital expenditure in the most recent fiscal year, USD millions (positive).
        capex_prior: Capital expenditure in the prior fiscal year, USD millions (positive).
        revenue_current: Revenue in the most recent fiscal year, USD millions.
        revenue_prior: Revenue in the prior fiscal year, USD millions.
    """
    capex_growth = capex_current / capex_prior - 1
    revenue_growth = revenue_current / revenue_prior - 1
    result = {"triggered": capex_growth > revenue_growth,
              "capex_growth_pct": round(100 * capex_growth, 1), "revenue_growth_pct": round(100 * revenue_growth, 1)}
    tool_calls.append({"tool": "capex_vs_revenue", "inputs": {"capex_current": capex_current, "capex_prior": capex_prior,
                       "revenue_current": revenue_current, "revenue_prior": revenue_prior}, "result": result})
    return json.dumps(result)


@beta_tool
def cash_vs_profit(fcf_current: float, fcf_prior: float, net_income_current: float, net_income_prior: float) -> str:
    """Check whether free cash flow fell while net income rose, year over year.

    Args:
        fcf_current: Free cash flow in the most recent fiscal year, USD millions.
        fcf_prior: Free cash flow in the prior fiscal year, USD millions.
        net_income_current: Net income in the most recent fiscal year, USD millions.
        net_income_prior: Net income in the prior fiscal year, USD millions.
    """
    result = {"triggered": fcf_current < fcf_prior and net_income_current > net_income_prior,
              "fcf_change": round(fcf_current - fcf_prior), "net_income_change": round(net_income_current - net_income_prior)}
    tool_calls.append({"tool": "cash_vs_profit", "inputs": {"fcf_current": fcf_current, "fcf_prior": fcf_prior,
                       "net_income_current": net_income_current, "net_income_prior": net_income_prior}, "result": result})
    return json.dumps(result)


TOOLS_PROMPT = """You check two red flags in a company's financial figures, which are given below as JSON.
Call capex_vs_revenue once and cash_vs_profit once, passing figures copied from the JSON (current = most recent fiscal year).
Do no arithmetic yourself: the tools do the calculations. After both calls, reply with one short sentence per flag."""


def run_tool_flags(client: anthropic.Anthropic, figures: dict) -> list[dict]:
    tool_calls.clear()
    runner = client.beta.messages.tool_runner(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "medium"},
        system=TOOLS_PROMPT,
        tools=[capex_vs_revenue, cash_vs_profit],
        messages=[{"role": "user", "content": json.dumps(figures, indent=2)}],
    )
    for message in runner:
        add_usage(message.usage)
    return list(tool_calls)


# ---------- Run ----------

def load_figures(ticker: str) -> tuple[list[dict], dict]:
    """Figures extracted earlier by extract.py: the latest filing gives 'current', the one before gives 'prior'."""
    results = json.loads((DATA / f"{ticker}-results.json").read_text())
    current, prior = results[0]["extraction"], results[1]["extraction"]
    names = ["revenue", "net_income", "capital_expenditure", "free_cash_flow"]
    figures = {name: {"current": current[name]["value_usd_millions"], "prior": prior[name]["value_usd_millions"],
                      "line_item": current[name]["line_item"]} for name in names}
    figures["fiscal_years"] = {"current": "FY" + results[0]["filing"]["period_end"][:4],
                               "prior": "FY" + results[1]["filing"]["period_end"][:4]}
    return [r["filing"] for r in results], figures


def inputs_match(call: dict, figures: dict) -> bool:
    """Did Claude pass the tool exactly the figures we extracted?"""
    key = {"capex": "capital_expenditure", "revenue": "revenue", "fcf": "free_cash_flow", "net_income": "net_income"}
    for arg, value in call["inputs"].items():
        name, when = arg.rsplit("_", 1)
        if abs(value - figures[key[name]][when]) > 0.5:
            return False
    return True


def fmt(n: float) -> str:
    return f"{n:,.0f}"


def main():
    tickers = [t.upper() for t in sys.argv[1:]] or ["META", "AMZN", "MSFT", "JPM"]
    load_dotenv()
    client = anthropic.Anthropic()
    rows, report = [], {}

    for ticker in tickers:
        print(f"Checking {ticker}...")
        filings, figures = load_figures(ticker)
        years = figures["fiscal_years"]
        report[ticker] = {"figures": figures}

        # Flag 1
        life, excerpts = check_server_life(client, filings)
        report[ticker]["server_life"] = life.model_dump()
        if life.changed:
            for c in life.changes:
                rows.append({"company": ticker, "flag": "Server useful-life change", "triggered": "yes",
                             "numbers": f"{c.old_useful_life or 'old life not stated'} -> {c.new_useful_life}, effective {c.effective_date or '?'}"
                                        + (f"; impact: {c.disclosed_profit_impact}" if c.disclosed_profit_impact else "; impact not disclosed"),
                             "quote": c.quote, "source": c.source, "quote_found": quote_found(c.quote, excerpts)})
        else:
            rows.append({"company": ticker, "flag": "Server useful-life change", "triggered": "no", "numbers": "-",
                         "quote": life.no_change_quote or "(no sentence on server lives found)",
                         "source": life.no_change_source or "-", "quote_found": quote_found(life.no_change_quote, excerpts)})

        # Flags 2 and 3
        if figures["capital_expenditure"]["current"] is None or figures["free_cash_flow"]["current"] is None:
            for flag in ("Capex grew faster than revenue", "FCF fell while net income rose"):
                rows.append({"company": ticker, "flag": flag, "triggered": "not applicable",
                             "numbers": "no capex reported (bank)", "quote": "-", "source": "-", "quote_found": None})
            report[ticker]["tool_calls"] = []
            continue

        calls = run_tool_flags(client, figures)
        report[ticker]["tool_calls"] = calls
        by_tool = {c["tool"]: c for c in calls}
        f = figures
        evidence = {
            "capex_vs_revenue": (f"{f['capital_expenditure']['line_item']}: {fmt(f['capital_expenditure']['current'])} ({years['current']}) "
                                 f"vs {fmt(f['capital_expenditure']['prior'])} ({years['prior']}); {f['revenue']['line_item']}: "
                                 f"{fmt(f['revenue']['current'])} vs {fmt(f['revenue']['prior'])}"),
            "cash_vs_profit": (f"Free cash flow (OCF - capex): {fmt(f['free_cash_flow']['current'])} ({years['current']}) vs "
                               f"{fmt(f['free_cash_flow']['prior'])} ({years['prior']}); {f['net_income']['line_item']}: "
                               f"{fmt(f['net_income']['current'])} vs {fmt(f['net_income']['prior'])}"),
        }
        for tool, flag in (("capex_vs_revenue", "Capex grew faster than revenue"), ("cash_vs_profit", "FCF fell while net income rose")):
            call = by_tool.get(tool)
            if call is None:
                rows.append({"company": ticker, "flag": flag, "triggered": "not computed (tool not called)",
                             "numbers": "-", "quote": evidence[tool], "source": "statements", "quote_found": None})
                continue
            r = call["result"]
            numbers = (f"capex {r['capex_growth_pct']:+}% vs revenue {r['revenue_growth_pct']:+}%" if tool == "capex_vs_revenue"
                       else f"FCF {r['fcf_change']:+,} vs net income {r['net_income_change']:+,} ($M)")
            if not inputs_match(call, figures):
                numbers += "  [WARNING: tool inputs differ from extracted figures]"
            rows.append({"company": ticker, "flag": flag, "triggered": "yes" if r["triggered"] else "no",
                         "numbers": numbers, "quote": evidence[tool],
                         "source": f"{years['current']} and {years['prior']} 10-K statements", "quote_found": None})

    # ---------- Print the table, the check-by-hand list and the cost ----------
    print(f"\n{'Company':7} {'Flag':31} {'Triggered':15} {'Key numbers':55} Evidence")
    print("-" * 160)
    for r in rows:
        quote = r["quote"] if len(r["quote"]) <= 60 else r["quote"][:57] + "..."
        print(f"{r['company']:7} {r['flag']:31} {r['triggered']:15} {r['numbers'][:55]:55} {quote}")

    print("\nCheck by hand (search the filing for each quote):")
    n = 0
    for r in rows:
        if r["flag"] == "Server useful-life change" and r["quote"] != "-":
            n += 1
            found = "found word for word in the excerpts" if r["quote_found"] else "NOT found word for word: check carefully"
            print(f"\n{n}. {r['company']}, {r['source']} ({found})\n   \"{r['quote']}\"\n   Claude's reading: {r['numbers']}")
    print("\n(The capex and cash flags use the figures from extract.py, which were already checked against XBRL.)")

    cost = sum(tokens[k] / 1_000_000 * PRICE_PER_MTOK[k] for k in tokens)
    (DATA / "redflags.json").write_text(json.dumps({"table": rows, "details": report,
                                                    "cost": {"usd": round(cost, 4), **tokens}}, indent=2))
    print(f"\nAPI cost: ${cost:.4f} ({tokens['input']:,} input + {tokens['output']:,} output tokens)")
    print(f"Saved to {DATA / 'redflags.json'}")


if __name__ == "__main__":
    main()
