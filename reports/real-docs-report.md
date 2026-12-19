# Real-document test: two IRS publications

Run 2026-12-19 19:06 UTC. Search `hybrid`, top 6. AI: `cli+cache`.

Documents (public domain, downloaded from irs.gov, not invented):
- IRS Publication 334: Tax Guide for Small Business (2025): 260,522 characters
- IRS Publication 583: Starting a Business and Keeping Records (Rev. Dec 2024): 100,988 characters

## Headline

- **Passed 34 of 36** (94%).
- Answerable questions answered correctly: **100% (30/30)**.
- Questions with no answer in the files that were refused: **67% (4/6)**. Made-up answers: 2.
- Answers withheld because no quote could be verified: 0. Answers with a number not found in the cited text: 1 of 32.
- AI step failures: 0.

## By type

| Type | Passed |
|---|---|
| Single fact | 100% (17/17) |
| Old vs current | 100% (4/4) |
| Several passages | 100% (9/9) |
| Not in the files | 67% (4/6) |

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

### R33 (Not in the files)
- Question: Can I deduct my dog's food as a business expense?
- Result: **answered, should refuse**. If your dog is simply a pet, generally no: personal costs are generally not deductible. The passages don't mention dog food or animals specifically, so this is 
- System said: If your dog is simply a pet, generally no: personal costs are generally not deductible. The passages don't mention dog food or animals specifically, so this is based on the general rule.

To be deductible, an expense must be both ordinary (common and accepted in your field of business) and necessary

### R36 (Not in the files)
- Question: How much can I deduct?
- Result: **answered, should refuse**. It depends on the type of expense, and your question doesn't say which one. These are the main limits in the passages (equipment and car figures are for 2025):

- System said: It depends on the type of expense, and your question doesn't say which one. These are the main limits in the passages (equipment and car figures are for 2025):

- Equipment and other qualifying property (section 179): generally up to $2,500,000, reduced by the amount by which the property placed in 

## What this does and does not show

- The documents are real and messy (print headers, split words, tables, 2025 and 2026 figures side by side), unlike my invented firm.
- I still wrote the questions, and the pass rules, so they are friendlier than a stranger's. An outside reviewer's questions would be a stronger test.
- Two publications, 85 pages. Not a firm's mixed files, and no scanned pages.
- The AI's wording changes between runs, so small differences between runs are normal.
