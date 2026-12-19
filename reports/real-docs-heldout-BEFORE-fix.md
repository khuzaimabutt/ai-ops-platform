# Real-document test: two IRS publications

Run 2026-12-19 21:15 UTC. Search `hybrid`, top 6. AI: `cli+cache`.

Documents (public domain, downloaded from irs.gov, not invented):
- IRS Publication 334: Tax Guide for Small Business (2025): 260,522 characters
- IRS Publication 583: Starting a Business and Keeping Records (Rev. Dec 2024): 100,988 characters

## Headline

- **Passed 13 of 14** (93%).
- Answerable questions answered correctly: **100% (8/8)**.
- Questions with no answer in the files that were refused: **83% (5/6)**. Made-up answers: 1.
- Answers withheld because no quote could be verified: 0. Answers with a number not found in the cited text: 0 of 9.
- AI step failures: 0.

## By type

| Type | Passed |
|---|---|
| Single fact | 100% (7/7) |
| Several passages | 100% (1/1) |
| Not in the files | 83% (5/6) |

## Search alone (no AI), 8 questions with a known source string

| Method | Text | Found in top 3 | Found in top 6 | Rank score (MRR@6) | Missed at 6 |
|---|---|---|---|---|---|
| Keyword | raw PDF text | 88% | 88% | 0.81 | H06 |
| Keyword | cleaned | 88% | 88% | 0.88 | H06 |
| Meaning | raw PDF text | 88% | 100% | 0.78 | none |
| Meaning | cleaned | 88% | 100% | 0.82 | none |
| Both merged | raw PDF text | 88% | 100% | 0.84 | none |
| Both merged | cleaned | 88% | 88% | 0.88 | H06 |

Cleaning removes the print-proof header on every page and rejoins words split across lines. With 30 questions, one question is worth 3.3 points, so small differences are noise.

## Misses

### H12 (Not in the files)
- Question: What's the deadline?
- Result: **answered, should refuse**. You didn't say which deadline, so I'm assuming you mean the federal individual income tax return (Form 1040 or 1040-SR).

- Calendar-year 2025 return: due April
- System said: You didn't say which deadline, so I'm assuming you mean the federal individual income tax return (Form 1040 or 1040-SR).

- Calendar-year 2025 return: due April 15, 2026.
- Fiscal-year filers: due the 15th day of the 4th month after the fiscal year ends.
- With an extension (Form 4868): calendar-yea

## What this does and does not show

- The documents are real and messy (print headers, split words, tables, 2025 and 2026 figures side by side), unlike my invented firm.
- I still wrote the questions, and the pass rules, so they are friendlier than a stranger's. An outside reviewer's questions would be a stronger test.
- Two publications, 85 pages. Not a firm's mixed files, and no scanned pages.
- The AI's wording changes between runs, so small differences between runs are normal.
