# Free public demo on Hugging Face Spaces

Costs nothing and needs no card. The copy has no AI key and no Claude login, so visitors can only open the saved example questions and nobody can run up a bill. Everything in it is fictional.

## What a visitor gets
Pick a person, click an example question, see the sourced answer, the approvals page, the audit log and the results page. A brand-new question shows "No AI is connected, so only the saved example questions can be answered."

## One-time setup (about 10 minutes)
1. Sign in at huggingface.co (free).
2. Create a Space: SDK **Docker**, template **Blank**, hardware **CPU basic (free)**, visibility **Public**.
3. Build the upload folder:  `powershell -File deploy\make-space.ps1 -Out D:\ai-ops-space`
4. Put the files in the Space. Either drag the contents of `D:\ai-ops-space` into the Space's **Files** tab (Add file, Upload files), or use git:
   `cd D:\ai-ops-space; git init; git add .; git commit -m "demo"; git remote add space https://huggingface.co/spaces/<you>/<space-name>; git push space master:main`
   Git asks for your username and an access token with *write* permission. You type those yourself.
5. The Space builds for a few minutes (it downloads the small search model once). When it says Running, open it and click an example question.

## Known limits
- Anyone can press "reset demo", so the state you see may have been changed by another visitor.
- Free Spaces go to sleep after a while and wake on the next visit, which takes about a minute.
- The saved answers were produced with the instructions in the repo at the time. Changing the answer instructions changes the cache keys, so re-run the examples before rebuilding.
