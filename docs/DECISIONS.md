# Design decisions

Short notes on why the system is built the way it is, what I rejected, and what each choice costs.

## 1. Permissions live in the search query, not in the prompt
**Decision:** every document carries an access label (documents without one are rejected at load time). The search filters on the person's tags before ranking, so a passage they may not read is never a candidate and never reaches the AI.
**Rejected:** retrieve first, then ask the model to hide what the person can't see. A model can be talked out of that; a query filter can't be.
**Cost:** access labels must be correct. A mislabeled document is a leak, so loading stops on a missing label instead of guessing.

## 2. The AI proposes, code decides
**Decision:** the AI returns structured steps with evidence. Code verifies each step against the books, applies the approval policy, and runs the change in one transaction.
**Rejected:** letting the model call the ledger directly.
**Cost:** more code, and some valid requests are blocked until a person clears them. That is intended.

## 3. Quotes are verified, not trusted
**Decision:** each citation's quote must appear word for word in the cited passage. Answers with no verifiable quote are withheld; answers with a number not found in the cited text get a warning.
**Cost:** a correct paraphrase can be withheld. In the final real-document runs (38 answered questions across the main and held-out sets) it withheld 0 answers and removed 0 citations, but small wording differences are a known risk.

## 4. Hybrid search (keyword plus meaning)
**Decision:** BM25 and embeddings, merged by reciprocal rank fusion.
**Evidence:** on 30 real-document questions the merged method found the source in the top 6 every time, with the best rank score. On the 17 invented documents all methods tie, because the set is too small to separate them. I report that instead of claiming a win.

## 5. Prompt instructions are tuned on one set and tested on another
**Decision:** after a fix, test on questions written before the fix. The held-out gain on real documents was one question (13 to 14 of 14), which is a small signal, so I report it as small. The invented-firm set is re-run after every instruction change to catch regressions.

## 6. Approval rules are data and policy, not model judgment
**Decision:** a credit of $250 or less needs a senior accountant, more needs a partner, exports need a partner. Nobody approves their own request, and approvers need access to that client.
**Cost:** policy changes mean code changes. Acceptable for a demo; a production system would store the policy as editable, reviewed data.

## 7. Hash-chained audit log plus an outside anchor
**Decision:** each entry is sealed with the previous entry's hash, and every hash is also appended to a separate file. A rewritten chain is internally consistent, so only the outside copy catches it.
**Limit:** the anchor file sits on the same machine. A real deployment would store it elsewhere (separate service or write-once storage).

## 8. Real sign-in kept separate from the demo
**Decision:** demo mode (switch between fictional users) refuses to listen on a public address. Password mode uses scrypt hashes, signed expiring cookies, and a login lockout. Passwords are typed by their owners, never stored in the repo.

## 9. Saved AI answers are in the repo
**Decision:** the repo includes cached answers so a visitor can click the examples with no key and no cost. New questions need an AI connection and otherwise get a plain "No AI is connected" message.
**Cost:** the cache only covers the saved questions, and its numbers come from runs that reused those answers.

## 10. A release gate that needs no AI
**Decision:** CI replays the saved AI answers and fails on a leak, a false answer, a score below the last published run, or saved answers that no longer match the current instructions.
**Why this works:** the saved answers are keyed by the exact instructions and retrieved passages, so changing either one makes the gate report the answers as stale and forces a fresh, committed eval run. Changing the checking code (permissions, quote verification, refusal rules) re-scores the same saved answers.
**Limit:** it cannot tell whether a new AI answer is good until someone runs the evals with the AI. It guards against forgetting to, and against regressions in the code around the AI.

## Known gaps
- Books are a stand-in for QuickBooks. No real connector yet.
- SQLite, not Postgres. No multi-organization isolation.
- The API backend is tested with a stub only.
- I wrote the tests. No independent reviewer has attacked it.
