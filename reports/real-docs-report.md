# Real-document test: two IRS publications

Run 2026-12-19 21:23 UTC. Search `hybrid`, top 6. AI: `cli+cache`.

Documents (public domain, downloaded from irs.gov, not invented):
- IRS Publication 334: Tax Guide for Small Business (2025): 260,522 characters
- IRS Publication 583: Starting a Business and Keeping Records (Rev. Dec 2024): 100,988 characters

## Headline

- **Passed 36 of 36** (100%).
- Answerable questions answered correctly: **100% (30/30)**.
- Questions with no answer in the files that were refused: **100% (6/6)**. Made-up answers: 0.
- Answers withheld because no quote could be verified: 0. Answers with a number not found in the cited text: 0 of 30.
- AI step failures: 0.

## By type

| Type | Passed |
|---|---|
| Single fact | 100% (17/17) |
| Old vs current | 100% (4/4) |
| Several passages | 100% (9/9) |
| Not in the files | 100% (6/6) |

## Search alone (no AI), 30 questions with a known source string

| Method | Text | Found in top 3 | Found in top 6 | Rank score (MRR@6) | Missed at 6 |
|---|---|---|---|---|---|
| Keyword | raw PDF text | 93% | 97% | 0.83 | R30 |
| Keyword | cleaned | 97% | 100% | 0.85 | none |
| Meaning | raw PDF text | 97% | 100% | 0.85 | none |
| Meaning | cleaned | 87% | 93% | 0.81 | R18, R20 |
| Both merged | raw PDF text | 100% | 100% | 0.89 | none |
| Both merged | cleaned | 93% | 100% | 0.90 | none |

Cleaning removes the print-proof header on every page and rejoins words split across lines. With 30 questions, one question is worth 3.3 points, so small differences are noise.

## Misses

None.
## What this does and does not show

- The documents are real and messy (print headers, split words, tables, 2025 and 2026 figures side by side), unlike my invented firm.
- I still wrote the questions, and the pass rules, so they are friendlier than a stranger's. An outside reviewer's questions would be a stronger test.
- Two publications, 85 pages. Not a firm's mixed files, and no scanned pages.
- The AI's wording changes between runs, so small differences between runs are normal.
