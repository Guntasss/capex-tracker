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
- Update `learning-log.md` after every step that matters, without being asked. It has two sections: **Glossary** (new terms, 2–3 lines each) and **Progress** (what was done, what broke, how it was fixed). Keep entries short and in plain English.
- The owner is learning as they build, so explain changes in plain language.
