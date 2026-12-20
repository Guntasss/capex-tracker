# Project Notes

## Glossary

**API**: A way for one program to talk to another over the internet. Our scripts use Anthropic's API to send text to Claude and get answers back.

**API key**: A secret password that tells Anthropic the requests come from your account, so they can be billed to you. Anyone who has it can spend your credits, so it must stay private.

**.env**: A file holding secrets and settings (your API key, your SEC contact email). Scripts load it with `python-dotenv`, so secrets never go into the code itself.

**.gitignore**: A list of files Git should never save. It keeps `.env`, `.venv/` and the downloaded `data/` folder out of your commits.

**Virtual environment (.venv)**: A private folder of Python packages just for this project. It stops this project's packages clashing with other projects on your Mac.

**Sandbox**: A safety fence around the commands Claude Code runs. It limits which files and websites they can touch, which is why some steps fail when Claude runs them.

**The ! command**: Typing `! <command>` at the Claude Code prompt runs it yourself, outside the sandbox. We use it when the sandbox blocks something, like downloads, API calls or Git commits.

**Git commit**: A saved snapshot of the project's files with a short message. You can always look back at a commit or return to it.

**Tokens**: The small chunks of text (roughly ¾ of a word) that the API counts and charges for. Opus 5.5 costs $4 per million tokens in and $20 per million out.

**SEC EDGAR**: The US government database of company filings. It's free, but every request must include a contact email (the "User-Agent").

**10-K**: A company's annual report to the SEC, including its income statement and cash flow statement.

**XBRL**: Tags inside filings that label each number in a machine-readable way. We use SEC's XBRL "company facts" as the answer key to check Claude's extraction.

**Ticker and CIK**: A ticker is a company's short stock-market name (AMZN). The CIK is SEC's own ID number for the company, which EDGAR uses to find its filings.

**Regression check**: Re-running an old test after a change, to make sure the change didn't break what already worked. We re-check Meta's and Amazon's statement cut-outs after each change to the finder.

**Unverified figure**: A number Claude extracted that the XBRL answer key can't check, usually because the company used its own custom tag. We report these separately instead of counting them as right or wrong.

**Tool use**: Letting Claude call Python functions we wrote. Claude decides which function to call and with what numbers; Python does the work and sends the answer back. We use it so calculations are done by code, not estimated by the model.

**Useful life**: How many years a company spreads the cost of an asset over (depreciation). Making servers "last" longer lowers yearly depreciation and raises reported profit without any change in cash, so a change is a red flag worth checking.

**Streamlit**: A Python library that turns a script into a web page you open in your browser. The app runs on your Mac only (at localhost), so nothing is published.

**Claude skill**: A folder of instructions (SKILL.md) and optional scripts that teaches Claude a task. You upload it once as a zip in the Claude app, and Claude uses it whenever a request matches, with no code or API key needed from the user.

**GitHub / public repo**: GitHub hosts copies of Git repositories online. A public repo can be read by anyone, including every file and every past commit, so secrets must never have been committed, not just deleted later.

**Streamlit Community Cloud**: Streamlit's free hosting. It runs `app.py` straight from a GitHub repo, so the app must work from the files in the repo alone.

**JSON / structured output**: JSON is a simple text format for data that code can read. We give Claude a fixed template (the fields we want), and the API makes sure the reply fits it exactly.

**Free cash flow**: Cash left over after paying for new buildings and equipment. Here it's operating cash flow minus capex, the simple definition (Meta's own also subtracts finance lease payments).

## Progress

**2026-12-20: Project setup.** Created `.venv`, `.env`, `.gitignore`, `requirements.txt`, `CLAUDE.md` and this file, then installed `anthropic` and `python-dotenv`.
Broke: pip couldn't download because the sandbox blocks macOS's certificate check. Fixed by telling pip to use its own certificate list (`--use-deprecated=legacy-certs`).
Broke: the sandbox wouldn't let Claude create the Git repository. Fixed by running `git init` and the first commit yourself with `!`.

**2026-12-20: First API call.** `test_claude.py` loads the key from `.env`, sends "Hello" to Claude Opus 5.5 and prints the reply. It used 11 tokens in and 13 out.
Broke: the call failed inside the sandbox (same certificate block). Fixed by running the script yourself with `!`, and it worked first time.
Then removed the automatic fallback, so every call uses Opus 5.5 only.

**2026-12-20: First extraction version written.** `download.py` fetches Meta's last two 10-Ks and its XBRL facts. `extract.py` sends only the two statements to Claude, gets the figures back as JSON with sources, then scores them against XBRL and prints the cost.
Broke: a privacy guard stopped Claude writing your email into `.env`. Fixed by giving you a `!` command to add it yourself.

**2026-12-20: First extraction run.** Downloaded Meta's FY2024 and FY2025 10-Ks with `download.py`, then ran `extract.py`. Claude pulled all 7 figures from both years, and 14 out of 14 matched SEC's XBRL data (100%).
The run cost $0.046 (6,772 tokens in, 936 out). Nothing broke; we checked the statement cut-outs on the Mac first, before spending money.

**2026-12-20: Added Amazon as a harder test.** The scripts now take a ticker (`python extract.py AMZN`), and the statement finder also accepts "STATEMENTS OF OPERATIONS" headings. Amazon lists the oldest year first and uses long, unusual labels.
Claude still read the year headings correctly and got 14 out of 14 right, for $0.045. Nothing broke, and Meta's statement cut-outs were re-checked to make sure the change didn't affect them.

**2026-12-20: Added Microsoft and JPMorgan.** Microsoft's headings have no "Consolidated", and its HTML split each table row over many lines; JPMorgan is a bank with no operating income or capex. Fixed the heading finder and text conversion, let Claude answer "not reported", and made `download.py` read older filing pages (JPMorgan's 2024 10-K was missing).
Microsoft: 12/12, plus 2 D&A figures XBRL can't check (custom tag; correct when checked by hand). JPMorgan: 14/14, including correctly saying "not reported" 6 times. About $0.05 each.

**2026-12-20: Regression check passed.** Re-ran Meta and Amazon with the new prompt and code: 14/14 each, same numbers as before. All four companies now pass with the same code, for about $0.05 per company.

**2026-12-20: Red-flag checks built.** `redflags.py` checks three flags: a change in server useful life (Claude reads every "useful life" paragraph from both 10-Ks), capex growing faster than revenue, and free cash flow falling while net income rose. The last two are calculated by Python functions that Claude calls as tools. JPMorgan gets "not applicable" for the two capex-based flags.
Safety checks: Python confirms each quote appears word for word in the filing, and that the numbers Claude passed to the tools match the extracted figures. Broke: Microsoft's page footers ("Item 8") were overwriting the section labels; fixed by skipping bare footer lines.

**2026-12-20: First red-flag run, and a page-break bug.** Capex grew faster than revenue at Meta, Amazon and Microsoft; free cash flow fell while net income rose at Amazon and Microsoft. Meta extended server lives to 5.5 years (+$2.59B net income in 2025); Amazon went 5→6 years in 2024, then 6→5 for some servers in 2025. All 5 quotes were found word for word. Cost $0.16.
Broke: Amazon's 2024 profit impact showed as "not disclosed" because a page break split the paragraph, and the half with the numbers wasn't sent to Claude. Fixed by rejoining paragraphs across page breaks. Lesson: when Claude seems wrong, check what text it was actually given.
Re-run after the fix: Amazon's 2024 impact now shows correctly (−$3.2B depreciation, +$2.5B net income); everything else unchanged. Cost $0.16.

**2026-12-20: Streamlit app.** `app.py` shows the saved results in the browser: an overview with headline stats, a company view (figures next to the XBRL answer key, then red flags with quotes), and the test cases. It reads only saved files and makes no API calls.
The run costs weren't saved anywhere (only printed), so `extract.py` and `redflags.py` now save them; until they're re-run the app uses the printed figures. Tested every page in Streamlit's test mode before opening it.
Found after launch: Streamlit listened on the whole network and sent usage statistics by default. Added `.streamlit/config.toml` so it only listens on this Mac (localhost) and sends nothing.

**2026-12-20: Red-flag checks as a Claude skill.** `skill/capex-red-flags/` holds a short SKILL.md plus `scripts/flags.py`, which does the capex and cash-flow arithmetic, so an analyst can upload a 10-K in the Claude app and get the same three flags as a table. Zipped as `capex-red-flags.zip` for upload (the zip isn't saved in Git; rebuild it from the folder).
Tested the script on all four companies' saved figures: same answers as `redflags.py`, including "not applicable" for JPMorgan. Not yet tried inside the Claude app itself.

**2026-12-20: Prepared for a public GitHub repo.** The app used to rebuild the XBRL answer key from the large companyfacts files; now `extract.py` saves the answer key inside each results file, and the app reads only those small files (no API key, no raw filings). `.gitignore` now keeps out only the raw 10-Ks, companyfacts files and the app log, which held this Mac's network addresses. Added README.md.
Tested by copying only the files Git would publish into a separate folder and running the app there with no key: same results. Secret scan of those files and all past commits found no keys, tokens or private addresses; the only personal detail is the author email Git stamps on every commit. Broke: the "localhost only" Streamlit setting would block Streamlit Cloud, so it moved into the local start command.

**2026-12-20: Polished the app for recruiters.** Renamed it "AI Capex Tracker". The Overview now opens with the key finding (capex grew about 4–5x as fast as revenue at Meta, Amazon and Microsoft), a bar chart, the stat tiles, a red-flag grid and a short "How it works" with limitations. Test cases became a table with one "What broke" box. Added a footer, a plain blue theme, and hid the Deploy and Rerun buttons from viewers.
The chart reads the growth rates the Python tool already calculated, so no numbers are retyped. Also told Git to ignore exported Claude Code chats, which contain the whole conversation.

**2026-12-20: Published on GitHub.** Installed the GitHub CLI (`gh`), logged in, and pushed all 12 commits to a public repo: github.com/Guntasss/capex-tracker. Before pushing, rewrote every commit to use a GitHub "noreply" email instead of a personal one, and checked none was left; that's only safe before anything is public.
`gh` warned that Git 2.39 couldn't handle its short-lived login token, and plain `git push` failed until `gh auth setup-git` linked Git to the `gh` login. Updated Git to 2.56 with Homebrew, which ended the warning.

**2026-12-20: Ready for Streamlit Cloud.** Split the package list: `requirements.txt` is now just what the app needs (streamlit, pandas, altair, jinja2), because Streamlit Cloud installs that file; the API and `.env` packages moved to `requirements-pipeline.txt`. The settings file has no "localhost only" line, so the cloud can reach the app; local runs add `--server.address localhost`.
Tested a fresh clone from GitHub, in a new environment with only the app packages and no `.env`: every page loaded with the same results (54/54). jinja2 is listed because the coloured red-flag grid needs it.
