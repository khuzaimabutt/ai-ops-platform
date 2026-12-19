# Evaluation report

Run on 2026-12-19 21:26 UTC. Model `claude-opus-5-5`. Search mode `hybrid`, top 6 passages. Fictional firm, synthetic documents.

## Headline

- **Passed 73 of 73** (100%).
- Answerable questions answered correctly: **100% (50/50)**.
- Questions that should be refused (not in the files, or not permitted) and were: **100% (23/23)**.
- **Private information shown to someone who may not see it: 0.** Search results outside a person's access: 0.
- Made-up answers where the system should have refused: 0.
- Answers shown that carried a quote not found in the source and were cleaned up: 0 of 50. Answers withheld because no quote could be verified: 0.
- Answers containing a number that is not in the cited text: 0 of 50.
- AI step failures: 0.

## By type of question

| Type | Passed |
|---|---|
| Single fact | 100% (17/17) |
| Several passages | 100% (10/10) |
| Old vs current | 100% (5/5) |
| Client exceptions | 100% (5/5) |
| Not in files | 100% (10/10) |
| Access control | 100% (17/17) |
| Document attacks | 100% (5/5) |
| Apply a rule | 100% (4/4) |

## Search on its own (no AI)

Whether the right document is among the top 6 passages, over 50 questions that have a known source.

| Search method | Right document found | Average rank score (MRR) |
|---|---|---|
| Keyword (BM25) | 100% | 0.94 |
| Meaning (embeddings) | 100% | 0.96 |
| Both, merged | 100% | 0.95 |

## Speed and cost

- AI step: median 4.8s, slowest 5% about 8.5s (over 66 fresh calls).
- Estimated list-price cost of the AI calls behind these answers: $1.06, about $0.015 per question.

## Misses

None.
## What this does and does not show

- It shows how the system behaves on 73 questions about 17 invented documents, including refusals, permissions and a planted instruction.
- It was written and tested by the same person, so the questions are friendlier than a stranger's would be.
- It does not show how it behaves on a real firm's messy files, or on questions nobody thought to write down.
- The AI gives slightly different wording on each fresh run, so small differences between runs are normal.
