"""Capex and cash red flags, calculated in code. Figures in millions; pass "none" for a figure the filing doesn't report.

Usage:
  python flags.py --revenue CUR PRIOR --net-income CUR PRIOR --ocf CUR PRIOR --capex CUR PRIOR
Capex is the purchases of property and equipment, as a positive number. Prints a JSON result.
"""

import argparse
import json


def number(text: str):
    return None if text.lower() in ("none", "null", "not reported", "n/a") else float(text.replace(",", ""))


parser = argparse.ArgumentParser()
for name in ("revenue", "net-income", "ocf", "capex"):
    parser.add_argument(f"--{name}", nargs=2, type=number, required=True, metavar=("CURRENT", "PRIOR"))
args = parser.parse_args()

(rev, rev0), (ni, ni0), (ocf, ocf0), (capex, capex0) = args.revenue, args.net_income, args.ocf, args.capex
result = {}

# Flag 2: capex grew faster than revenue
if None in (capex, capex0):
    result["capex_vs_revenue"] = {"triggered": "not applicable", "reason": "capex not reported"}
elif None in (rev, rev0):
    result["capex_vs_revenue"] = {"triggered": "not reported", "reason": "revenue not reported"}
else:
    capex_growth, revenue_growth = capex / capex0 - 1, rev / rev0 - 1
    result["capex_vs_revenue"] = {
        "triggered": "yes" if capex_growth > revenue_growth else "no",
        "capex_growth_pct": round(100 * capex_growth, 1),
        "revenue_growth_pct": round(100 * revenue_growth, 1),
    }

# Flag 3: free cash flow (operating cash flow - capex) fell while net income rose
if None in (capex, capex0):
    result["cash_vs_profit"] = {"triggered": "not applicable", "reason": "capex not reported, so no free cash flow"}
elif None in (ocf, ocf0, ni, ni0):
    result["cash_vs_profit"] = {"triggered": "not reported", "reason": "operating cash flow or net income not reported"}
else:
    fcf, fcf0 = ocf - capex, ocf0 - capex0
    result["cash_vs_profit"] = {
        "triggered": "yes" if fcf < fcf0 and ni > ni0 else "no",
        "fcf_current": fcf, "fcf_prior": fcf0, "fcf_change": fcf - fcf0,
        "net_income_change": ni - ni0,
    }

print(json.dumps(result, indent=2))
