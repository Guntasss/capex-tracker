# CLAUDE.md

## Project
capex-tracker is a Python tool that uses the Claude API to pull financial data out of SEC 10-K filings: capital expenditures, revenue, operating cash flow and similar figures, returned as structured data.

## Stack
- Python 3, in a virtual environment at `.venv/`
- `anthropic`: Claude API client
- `python-dotenv`: loads `ANTHROPIC_API_KEY` from `.env`

## Setup
```bash
source .venv/bin/activate
pip install -r requirements.txt
```
Put the API key in `.env` as `ANTHROPIC_API_KEY=...`.

## Conventions
- Never commit `.env` or print the API key.
- Add every new dependency to `requirements.txt`.
- Record what was learned in `learning-log.md` as the project grows.
- The owner is learning as they build, so explain changes in plain language.
