"""Download a company's two most recent 10-K filings and its XBRL company facts from SEC EDGAR into data/.
Usage: python download.py AMZN"""

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

COMPANIES = {  # ticker -> SEC's company ID (CIK)
    "META": "0001326801",
    "AMZN": "0001018724",
    "MSFT": "0000789019",
    "JPM": "0000019617",
}
DATA = Path("data")

if len(sys.argv) != 2 or sys.argv[1].upper() not in COMPANIES:
    sys.exit(f"Usage: python download.py TICKER   (one of: {', '.join(COMPANIES)})")
TICKER = sys.argv[1].upper()
CIK = COMPANIES[TICKER]

load_dotenv()
USER_AGENT = os.environ.get("SEC_USER_AGENT")
if not USER_AGENT:
    sys.exit("Set SEC_USER_AGENT in .env, e.g. SEC_USER_AGENT=capex-tracker you@example.com")


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    time.sleep(0.2)  # stay well under SEC's limit of 10 requests per second
    return data


DATA.mkdir(exist_ok=True)

# 1. The company's filing history, to find the latest 10-Ks.
#    Companies that file a lot (like banks) have older filings in extra pages, so read those until we have two.
submissions = json.loads(fetch(f"https://data.sec.gov/submissions/CIK{CIK}.json"))
pages = [submissions["filings"]["recent"]]
older = [f["name"] for f in submissions["filings"].get("files", [])]

tenks = []
while True:
    page = pages.pop(0)
    tenks += [{key: page[key][i] for key in ("accessionNumber", "primaryDocument", "reportDate", "filingDate")}
              for i, form in enumerate(page["form"]) if form == "10-K"]
    if len(tenks) >= 2 or not older:
        break
    pages.append(json.loads(fetch(f"https://data.sec.gov/submissions/{older.pop(0)}")))

filings = []
for tenk in tenks[:2]:
    accession = tenk["accessionNumber"]
    url = f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/{accession.replace('-', '')}/{tenk['primaryDocument']}"
    path = DATA / f"{TICKER}-10k-{tenk['reportDate']}.htm"
    path.write_bytes(fetch(url))
    filings.append({
        "accession": accession,
        "period_end": tenk["reportDate"],
        "filed": tenk["filingDate"],
        "url": url,
        "file": str(path),
    })
    print(f"Saved 10-K for period ending {tenk['reportDate']} -> {path}")

(DATA / f"{TICKER}-filings.json").write_text(json.dumps(filings, indent=2))

# 2. XBRL company facts: every tagged number the company has reported.
(DATA / f"{TICKER}-companyfacts.json").write_bytes(
    fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK}.json")
)
print(f"Saved XBRL company facts -> {DATA / f'{TICKER}-companyfacts.json'}")
