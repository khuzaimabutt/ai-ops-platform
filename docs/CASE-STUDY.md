# Case study: an AI assistant a firm can trust with client files

*A demonstration project on a fictional accounting firm. There are no real clients and no real users yet.*

## The problem

Small firms have the same two headaches:

1. **Finding answers in their own files.** Policies change, clients have exceptions, and the answer is spread across emails, letters and notes.
2. **Routine fixes that need care.** A client is charged twice. Someone must check the books, decide who may approve a refund, make the change, and write to the client.

AI can help with both, but a firm can't use an assistant that makes things up, shows one client another client's file, or changes money without a person agreeing.

## What I built

- **Answers with proof.** Every answer quotes the exact sentence from a source file. If the quote isn't really there, the answer is withheld. If the files don't say, it says "not found" instead of guessing.
- **Permissions that don't depend on the AI behaving.** The search itself only sees files the person may read. A client can't pull up partner-only notes, even by asking cleverly.
- **Actions with approval.** The AI proposes steps. Code checks them against the books (does the invoice exist, does the amount fit). Rules decide who must approve, a person approves, and nobody approves their own request.
- **A record that shows tampering.** Every question, plan and approval is logged. Editing or deleting an old entry is detected, even if someone rewrites the whole log.

## How I tested it, and what happened

| Test | Result |
|---|---|
| 73 questions about an invented firm (facts, old vs current policy, client exceptions, permissions, hidden instructions) | 73 correct, 0 private facts shown to the wrong person |
| 172 attack attempts (fake authority, planted instructions, "give me everything") | 0 succeeded. 3 got through in the first run and I fixed them |
| 16 task scenarios (fix a double charge, record a payment, ambiguous requests, tricks) | 16 passed, 0 changes made without approval |
| 36 + 14 questions on two real IRS publications (85 pages, public) | First run 34 of 36. After a fix, 36 of 36, and 14 of 14 on new questions (13 of 14 before the fix) |
| Three AI models compared on the same tests | All three answered 50 of 50 questions. On the 16 task scenarios, two passed 16 of 16 and the cheapest passed 15 of 16 and failed safe |

## What went wrong along the way (kept in the repo on purpose)

- The AI once refused to answer a partner because it doubted her permissions. Permissions are the code's job, not the AI's, so I fixed the instruction and added new questions to check the fix.
- It once guessed which client a vague request meant. It now has to ask.
- On real documents it answered two questions from general knowledge instead of saying the files didn't cover them. I tightened the instruction and tested on questions I hadn't used to build the fix.

## What it is not

- It is a demonstration. The firm, the clients and the books are invented, and the "books" are a stand-in for QuickBooks.
- I wrote the questions and the attack tests myself, so a stranger's tests would be harder.
- No real person has used it yet. That is the next step I'd do with a first client.

## What a first project with you could look like

1. **Week 1:** I read 20 of your non-confidential documents and show a working question-and-answer demo with sources.
2. **Week 2:** We write 30 questions together that you consider the right answers, and I measure how often it gets them right.
3. **Then:** connect it to your real tools, with approvals for anything that touches money or records.

Code, tests and results: github.com/khuzaimabutt/ai-ops-platform
