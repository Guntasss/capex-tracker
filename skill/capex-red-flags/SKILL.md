---
name: capex-red-flags
description: Red-flag check on a company's capital spending from its 10-K. Use when someone uploads one or two 10-K annual reports and asks for a capex, AI capex, AI spending or red-flag check. Checks for a change in server useful life, capex growing faster than revenue, and free cash flow falling while net income rises.
---

# Capex red-flag check

Run three checks on the uploaded 10-K(s). Use only the uploaded documents. If a figure isn't there, say "not reported"; if a check can't apply (for example, banks don't report capex), say "not applicable". Never guess or substitute a different line.

## 1. Server useful-life change

Find the property and equipment / depreciation accounting policy (usually Note 1 or the property and equipment note) and any "change in accounting estimate" paragraph. Did the company change the assumed useful life of servers or network equipment?

- Triggered = yes if it changed. Give the old and new life, the effective date, and any profit impact the company states (for example "increased net income by $2.59 billion").
- Quote the exact sentence word for word, and give its location: filing year, note or section name, and page number.
- If there was no change, triggered = no; quote the sentence that states the current server life, if there is one.

## 2 and 3. Capex vs revenue, and cash vs profit

Take these from the income statement and cash flow statement, for the most recent year and the year before (one 10-K shows both). Check the column headings: some companies put the oldest year first.

- Revenue, net income, operating cash flow, and capex (the "purchases of property and equipment" line, as a positive number). Keep the company's exact line labels for the evidence column.

Then run the script. Do all arithmetic in code: never calculate growth rates, free cash flow or differences yourself.

```
python scripts/flags.py --revenue CUR PRIOR --net-income CUR PRIOR --ocf CUR PRIOR --capex CUR PRIOR
```

Use `none` for any figure that isn't reported. Report the script's results as they are.

## Output

One table, then one line saying the arithmetic was done in code:

| Flag | Triggered | Key numbers | Evidence quote | Source |
|---|---|---|---|---|

- Triggered is yes, no, not reported or not applicable.
- Key numbers: old → new life and impact (flag 1); capex growth % vs revenue growth % (flag 2); change in free cash flow vs change in net income, in $ millions (flag 3).
- Evidence quote: the exact sentence (flag 1), or the line labels with both years' figures (flags 2 and 3).
- Source: filing year, statement or note, and page.
