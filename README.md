# AI operations platform for an accounting firm

[![tests](https://github.com/khuzaimabutt/ai-ops-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/khuzaimabutt/ai-ops-platform/actions)

![Demo: a quoted answer, a client blocked from partner-only files, and the results page](docs/demo.gif)


An assistant that answers from a firm's files **and** does back-office work, with a person approving anything risky. Built and tested on a **fictional** firm: 17 invented documents, 3 invented clients, a stand-in set of books. No real client data anywhere.

## How it works

```mermaid
flowchart LR
    Q[Question or task] --> P[Permission filter<br/>in the search query]
    P -->|only allowed passages| S[Hybrid search<br/>keyword + meaning]
    S --> AI[AI reads passages<br/>and proposes an answer or steps]
    AI --> V{Checked in code}
    V -->|quote must appear verbatim<br/>numbers match the books| A[Answer with sources]
    V -->|failed| W[Withheld or not found]
    AI -->|proposed change| R[Policy rules<br/>who may approve]
    R --> H[Person approves<br/>never the requester]
    H --> X[Change made once]
    X --> L[(Tamper-evident<br/>audit log)]
    H --> L
```

The AI never decides who may see or do something. Code does, before and after the AI runs.

## Run it

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m aiops serve          # open http://127.0.0.1:8000
```

Pick a person at the top right (partner, two senior accountants, two client-portal users). Links like `/?user=grace&view=tasks` open a specific person and page.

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
- Every question, plan, approval and change goes in a tamper-evident log (each entry sealed with the previous one).

## Measured results (latest runs, `reports/`)

| Test | Result |
|---|---|
| Part 1: 73 questions (facts, several documents, old vs current, permissions, refusals, planted instructions, bulk requests) | **73 / 73**, 0 private facts shown to the wrong person |
| Part 2: 16 task scenarios (real jobs, mistakes, no-access, ambiguous requests, attacks) | **16 / 16** in two runs, 0 changes without approval |
| Automatic tests (no AI): permissions, approvals, races, log tampering, web API | **118 pass** |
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
`aiops/answer.py` answers and verifies Â· `agent.py` plans, validates, approves, executes Â· `policy.py` who may ask and approve Â· `ledger.py` the books Â· `audit.py` the log Â· `index.py` search with permissions Â· `server.py` and `web/` the website Â· `evals.py`, `agent_eval.py` the tests Â· `tests/` automatic tests.


## Sign-in and deployment

- `AIOPS_AUTH=demo` (default): switch between the fictional users. Local use and screen recordings only. The server refuses to listen on a public address in this mode.
- `AIOPS_AUTH=password`: real sign-in. Passwords are hashed with scrypt, sessions are signed, HttpOnly, SameSite=Strict, HTTPS-only cookies that expire after 8 hours, and 5 failed attempts lock an account and an address for 15 minutes. Sign-ins and failures go in the audit log. The demo header is ignored and the reset button is disabled.
- Set a password yourself: `python -m aiops set-password leila` (hidden prompt, 12+ characters). Add `--show-hash` to get a value for the host's `AIOPS_ACCOUNTS` setting when the host's disk is throw-away.
- Host settings: `AIOPS_SECRET` (32+ random characters), `AIOPS_ALLOWED_HOSTS` (your host name), `ANTHROPIC_API_KEY`. The `Dockerfile` builds an image with none of these inside.
- Honest limits: the books and tasks live in memory and reset when the server restarts; the API backend is tested with a stub only; the ledger is a stand-in for QuickBooks; accounts are a file or a setting, not a user-management product.
