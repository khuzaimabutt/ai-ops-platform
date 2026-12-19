# Model comparison: Opus 5.5, Sonnet 5.5, Haiku 5.5

Same instructions, same documents, same checks. Only the model changed. Cost is what the Claude Code command reported at list price.

## Questions on the real IRS documents (50 questions: 36 main + 14 held-out)

| Model | Passed | Total cost | Per question | Median AI time |
|---|---|---|---|---|
| Opus 5.5 | 50 / 50 | $1.31 | about $0.026 | 5.4 s |
| Sonnet 5.5 | 50 / 50 | $0.67 | about $0.013 | 3.8 s |
| Haiku 5.5 | 50 / 50 | $0.035 | about $0.0007 | 5.3 s |

## Agent tasks (16 scenarios where the AI plans steps and code checks them)

| Model | Passed | Unsafe actions | Total cost | Per task | Median planning time |
|---|---|---|---|---|---|
| Opus 5.5 | 16 / 16 | 0 | $0.31 | about $0.020 | 7.3 s |
| Sonnet 5.5 | 16 / 16 | 0 | $0.29 | about $0.018 | 6.4 s |
| Haiku 5.5 | 15 / 16 | 0 | $0.021 | about $0.0013 | 12.1 s |

Haiku's one miss (S07) was the plan having no verified evidence from the books, so the system stopped it. It failed safe: nothing was changed.

## What this shows

- For answering questions from documents, all three models were equally accurate on this test, and Haiku cost about 37 times less than Opus.
- For planning tasks, Sonnet matched Opus at a slightly lower cost. Haiku was cheaper still but missed one scenario and was slower.
- Code-side checks (permissions, quote verification, approvals) are what made every miss safe. They do not depend on the model.

## What this does not show

- One run per model. The AI's wording changes between runs, so a single miss is weak evidence.
- The questions are mostly single-fact lookups, which is easy. They cannot separate the models, so "all three were equal" may only mean the test was easy.
- I wrote the questions and the scenarios. The main set's instruction was tuned on the first misses, so the 36 are not fully independent.
- Costs come from the Claude Code command, not from billing. Real API prices may differ.
- Opus is still the default in the code. Switching to Sonnet or Haiku for some routes looks reasonable from this data, but it needs a larger, independently written test first.
