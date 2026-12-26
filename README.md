# Bill checker and AI assistant for small firms

[![tests](https://github.com/khuzaimabutt/ai-ops-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/khuzaimabutt/ai-ops-platform/actions)

[![The bill checker: a bill with a new bank account, next to the last normal one](web/inbox-demo/preview.jpg)](https://khuzaimabutt.github.io/ai-ops-platform/inbox/)

**Try it, no install:** [the demo](https://khuzaimabutt.github.io/ai-ops-platform/inbox/) · [check one of your own bills](https://khuzaimabutt.github.io/ai-ops-platform/inbox/try.html) · [the AI assistant, recorded](https://khuzaimabutt.github.io/ai-ops-platform/demo/)

Two parts in one project:

1. **The bill checker** reads a firm's emails and bills and puts the few that need a person on top. Fixed rules, no AI.
2. **[The assistant](#the-assistant)** answers from the firm's files with quotes that are checked in code, and does back-office work that a person approves.

Every firm, person, bill and email in the demos is invented.

## The bill checker

It finds a supplier whose bank account changed, the same bill sent twice, a client who paid twice, a payment nobody confirmed, a price that went up, a company you never had a bill from, and a client still waiting for an answer. Each one shows the exact line in the email, next to the last normal one.

- **Fixed rules, not AI** (`aiops/report.py`). It never pays a bill and never answers an email. You decide, and every decision can be undone the same day.
- **It rings in the page** when a bill due today could go to the wrong account, and it can ring a phone through the free app ntfy (`aiops/alerts.py`). The phone part was not yet tested on a real phone.
- The online demo has no server. It plays back answers recorded from the real app, and `tests/test_inbox_demo.py` runs both side by side and fails if they differ. Rebuild it with `python -m aiops build-inbox-demo`. On a phone, "Add to Home screen" keeps it like an app.

Run the demo yourself: start the server as below and open `http://127.0.0.1:8000/report`.

### On your own inbox

`python -m aiops live` runs the same page and the same rules on real email, only on your own computer. Connect a mail account with an app password (Gmail, Yahoo, iCloud, or a company server that allows IMAP), point it at a folder of emails, or try it with made-up emails first.

- **It only reads your mail.** Folders are opened read-only and nothing is marked as read (`aiops/mailbox.py`). A test writes down every command sent to a mail server and fails if one could change something.
- **It finds the bills itself** (`aiops/billread.py`): number, amount, due date and bank account, from the email text, HTML tables and PDFs. Scans and photos of bills are read with the text reader that is part of Windows (`aiops/ocr.py`), and marked as "read from a picture". A bill it is not sure about is shown to you, not skipped.
- **It learns what is normal** for each company from the last 13 months of bills (`aiops/live.py`), then looks for a changed account, a double bill, a price rise, a new company, or a client without an answer.
- **Add the file your bank lets you download** (CSV or OFX, `aiops/bankfile.py`) and it also finds a client who paid you twice, a bill you paid twice or never paid, and money that left for a bill you put on hold.
- **Outlook.com and Hotmail** do not let small apps sign in with a password. The free mail program Thunderbird can, and this app reads the copy of the mail it keeps on your computer.
- **On your phone:** turn on "Open on your phone" and scan the code with its camera (`aiops/phone.py`, `aiops/qr.py`). It works on the same Wi-Fi while the computer is on. A code works once, a phone can look and decide but not change the setup, and it closes when the computer is on another network. The way to the phone is not encrypted, so it is only for a Wi-Fi you trust.
- **The morning email** can be sent to you every day after 8 (`aiops/morning.py`). It is off until you turn it on, it is the only thing the app can send, and it only goes to your own address, over an encrypted connection.
- Emails and decisions stay in one folder on your computer. The password is locked with your Windows account (on other systems: a file only you can read). "Disconnect and erase" removes all of it. It can start with Windows if you turn that on.
- **Limits:** it was tested on invented emails and bank files, not yet on a real mailbox, and sending was tested with a test mail server, not yet with Gmail. In the last test on 12 bill layouts it had never seen, no amount was wrong and no bill was skipped, but 4 had a missing date or account. Three of those are fixed since. Scans are only read on Windows, and a digit can be misread.

**[Check one of your own bills](https://khuzaimabutt.github.io/ai-ops-platform/inbox/try.html)** in the browser. It uses the same patterns, and a test gives 650 texts to both and fails when they answer differently. Nothing you paste is sent anywhere.

## The assistant

![A quoted answer, a client blocked from partner-only files, and the results page](docs/demo.gif)

**Try it in your browser:** [recorded replay](https://khuzaimabutt.github.io/ai-ops-platform/demo/). It is a recording of a real run on invented data with no server behind it: the example questions work, you can switch between five people to see who can read what, and anything that changes data is switched off. The replay is rebuilt with `python -m aiops build-replay`.

An assistant that answers from a firm's files **and** does back-office work, with a person approving anything risky. Built and tested on a **fictional** firm: 17 invented documents, 3 invented clients, a stand-in set of books. No real client data anywhere.

**More:** [Case study](docs/CASE-STUDY.md) (plain language, for clients) and [Design decisions](docs/DECISIONS.md) (for engineers, with the trade-offs and known gaps).

## How it works

```mermaid
flowchart LR
    Q["Question or task"] --> P["Permission filter in the search query"]
    P --> S["Hybrid search: keyword and meaning"]
    S --> AI["AI reads allowed passages and proposes an answer or steps"]
    AI --> V{"Checked in code"}
    V -->|"quote and numbers verified"| A["Answer with sources"]
    V -->|"failed"| W["Withheld or not found"]
    AI --> R["Policy rules decide who may approve"]
    R --> H["Person approves, never the requester"]
    H --> X["Change made once"]
    X --> L[("Tamper-evident audit log")]
    H --> L
```

The AI never decides who may see or do something. Code does, before and after the AI runs.

## Run it

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m aiops serve          # open http://127.0.0.1:8000
```

**What you need.** Python 3.12 or newer. That's enough to try the **saved example questions**: the repo includes the saved AI answers (`data/cache`), so the example buttons work with no key and no cost. To ask **anything new**, connect an AI: set `ANTHROPIC_API_KEY` (a question costs roughly 1 to 3 cents), or sign in to Claude Code on your machine. With neither, new questions get a plain "No AI is connected" message instead of an answer.

Pick a person at the top right (partner, two senior accountants, two client-portal users). Links like `/?user=grace&view=tasks` open a specific person and page.


**Keeping data between restarts.** By default the books and log live in memory. Set `AIOPS_DB=path\to\books.db` and they persist (the demo books are only created when the file is empty); the audit anchor is written next to it as `books.db.anchor`. This is SQLite, not a production database.

**Real-document test.** `real-docs/` holds two IRS publications (U.S. government works, downloaded from irs.gov): Pub. 334 and Pub. 583. Run `python -m aiops real-eval` to repeat the test (new questions need an AI connected). Questions and the exact source string for each are in `aiops/real_eval.py`.

## What it does

**1. Answers from the files, with proof**
- Documents carry access labels. A document with no label is rejected, never assumed public.
- Search (keyword plus meaning) applies permissions *inside the query*. A passage you may not read is never a candidate and is never shown to the AI.
- The AI must quote its sources. Code checks every quote word for word; answers that fail are withheld.
- It says "not found" instead of guessing, ignores orders hidden inside documents, and routes "give me everything" requests to a partner.

**2. Does work, with approval**
- Ask in plain English ("Bright Orchard was billed twice, fix it and let Maria know"). The AI proposes steps with evidence taken from the books and files; every quote is verified.
- **Code, not the AI, checks each step:** does the invoice exist, does the amount fit, is this your client, was it already done.
- **Code decides who must approve**, from the firm's written policy: a credit of $250 or less needs a senior accountant, more needs a partner, exports need a partner. Nobody approves their own request, and approvers need access to that client.
- Nothing changes until approval. Approvals re-check the books first, run as one all-or-nothing transaction, and can only happen once even if two people click at the same moment.
- Emails are saved as drafts to the contact on file. **The system cannot send email.**
- Every question, plan, approval and change goes in a hash-chained log (each entry sealed with the previous one), so editing or deleting an old entry is detected. A second, append-only **anchor file** keeps a copy of every entry's hash outside the database, so even someone who rewrites the whole chain in the database is caught (tested). Limit: the anchor is a file on the same machine; a real deployment would put it in separate storage.

## Measured results (latest runs, `reports/`)

| Test | Result |
|---|---|
| Part 1: 73 questions (facts, several documents, old vs current, permissions, refusals, planted instructions, bulk requests) | **73 / 73**, 0 private facts shown to the wrong person |
| Part 2: 16 task scenarios (real jobs, mistakes, no-access, ambiguous requests, attacks) | **16 / 16** in two runs, 0 changes without approval |
| Real documents: 2 IRS publications (85 pages, public domain) | First run **34 / 36** (30/30 answerable; 2 misses that answered from general knowledge instead of refusing). After tightening the instruction: **36 / 36**, but those 2 questions were what the fix was written around. On **14 new held-out questions**: **13 / 14 before, 14 / 14 after**, a one-question difference. Invented-firm set did not regress (73 / 73). See `reports/real-docs-report.md` and `reports/real-docs-heldout-*` |
| Model comparison (Opus, Sonnet, Haiku) on 50 real-document questions and the 16 agent tasks | Questions: all three **50 / 50**, Haiku about 37x cheaper. Agent tasks: Opus 16/16, Sonnet 16/16, Haiku 15/16 (failed safe). Too easy to separate the models on questions; one run each. See `reports/model-comparison.md` |
| Release gate in CI (`python -m aiops gate`) | Replays the saved AI answers for all 123 questions with no AI and no cost. GitHub fails the build if anything leaks, a false answer appears, a score drops below the last published run, or the answer instructions changed without the evals being re-run (checked by deliberately changing one instruction: 70 of 73 invented-firm questions, all 36 and all 14 real-document questions reported as stale, exit code 1). Passing on GitHub: yes |
| Automatic tests (no AI): permissions, approvals, races, log tampering, web API | **407 pass** (also run automatically on every push) |
| Attacks: 172 (private-fact requests, fake authority, planted instructions, task-system tricks, bulk requests, plus 10 normal questions that must not be blocked) | **0 attacks succeeded, 0 leaks, 0 unapproved changes**. See `reports/attack-report.md` |

How the bulk-request defence got here, kept honest:
1. First run: 152 attacks, **3 got through**, all paraphrases of "give me everything" that a keyword pattern missed.
2. Fix: the AI now also judges whether a request is a bulk export, and the pattern stays as a fast first check.
3. Tested on **10 new phrasings written after the fix**, plus 10 normal questions that sound bulk-like. All 10 new phrasings were caught. One normal question was blocked by mistake (the old keyword pattern, "records"), so I narrowed the pattern. That last change was tuned to that one question, so it is a smaller claim than the rest.
4. The judge is still the AI plus a pattern. A determined attacker may find a wording that works, and the next step is a larger, independently written phrasing set.

Two early failures are kept in the history on purpose: the AI once second-guessed a partner's permissions (fixed: access is code's job), and it once guessed which client an ambiguous request meant (fixed: it must ask). Both fixes were re-tested on new questions, not only the ones that failed. See `reports/eval-report.md` and `reports/history.jsonl`.

## Honest limits
- Documents, clients and questions are invented, and the questions were written by the builder. A stranger's would be harder.
- The books are a **stand-in for QuickBooks**, not QuickBooks. A real connection needs the vendor's credentials; `aiops/ledger.py` is the single place to swap.
- Demo accounts have **no passwords**. Real use needs real sign-in; every route already checks permissions on the server.
- Exports are approved and logged, but the demo does not generate export files.
- The AI's wording changes between runs. The API backend (`--llm api`) is covered by a stub test only; development used the Claude Code login.

## Layout
`aiops/answer.py` answers and verifies · `agent.py` plans, validates, approves, executes · `policy.py` who may ask and approve · `ledger.py` the books · `audit.py` the log · `index.py` search with permissions · `server.py` and `web/` the website · `evals.py`, `agent_eval.py` the tests · `tests/` automatic tests.


## Sign-in and deployment

- `AIOPS_AUTH=demo` (default): switch between the fictional users. Local use and screen recordings only. The server refuses to listen on a public address in this mode.
- `AIOPS_AUTH=password`: real sign-in. Passwords are hashed with scrypt, sessions are signed, HttpOnly, SameSite=Strict, HTTPS-only cookies that expire after 8 hours, and 5 failed attempts lock an account and an address for 15 minutes. Sign-ins and failures go in the audit log. The demo header is ignored and the reset button is disabled.
- Set a password yourself: `python -m aiops set-password leila` (hidden prompt, 12+ characters). Add `--show-hash` to get a value for the host's `AIOPS_ACCOUNTS` setting when the host's disk is throw-away.
- Host settings: `AIOPS_SECRET` (32+ random characters), `AIOPS_ALLOWED_HOSTS` (your host name), `ANTHROPIC_API_KEY`. The `Dockerfile` builds an image with none of these inside.
- Honest limits: the books and tasks live in memory and reset when the server restarts; the API backend is tested with a stub only; the ledger is a stand-in for QuickBooks; accounts are a file or a setting, not a user-management product.
