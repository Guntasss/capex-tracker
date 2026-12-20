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
submissions = json.loads(fetch(f"https://data.sec.gov/submissions/CIK{CIK}.json"))
recent = submissions["filings"]["recent"]
tenks = [i for i, form in enumerate(recent["form"]) if form == "10-K"][:2]

filings = []
for i in tenks:
    accession = recent["accessionNumber"][i]
    doc = recent["primaryDocument"][i]
    url = f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/{accession.replace('-', '')}/{doc}"
    path = DATA / f"{TICKER}-10k-{recent['reportDate'][i]}.htm"
    path.write_bytes(fetch(url))
    filings.append({
        "accession": accession,
        "period_end": recent["reportDate"][i],
        "filed": recent["filingDate"][i],
        "url": url,
        "file": str(path),
    })
    print(f"Saved 10-K for period ending {recent['reportDate'][i]} -> {path}")

(DATA / f"{TICKER}-filings.json").write_text(json.dumps(filings, indent=2))

# 2. XBRL company facts: every tagged number the company has reported.
(DATA / f"{TICKER}-companyfacts.json").write_bytes(
    fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK}.json")
)
print(f"Saved XBRL company facts -> {DATA / f'{TICKER}-companyfacts.json'}")
