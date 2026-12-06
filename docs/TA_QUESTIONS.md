# Questions a TA could ask, by phase

For Agam to practice. If an answer is not obvious, ask Claude Code to walk through the code.

## C0 scaffold
1. Why does `/health` not touch the database, and why is it not called `/healthz`?
2. Why did every request return 500 on the first deploy while tests passed locally, and what stops that now?
3. What can the `scout-run` and `scout-build` service accounts each do?

## C1 EDGAR client
1. What happens, step by step, when `SecClient.get()` receives a 302 to another host?
2. How does the token bucket keep us under SEC's 10 requests per second, and what bug did its test find?
3. How does `find_sections` skip the table of contents, and what does it do for Intel's 10-K?

## C2 research loop, G1, G2
1. Walk through one research round. Which steps are the LLM and which are code?
2. A model returns a quote with curly quotes replaced by straight ones. Does G1 keep it? Why is that still "exact"?
3. Why is the exposed company taken from EDGAR metadata instead of from the model's `company_name`?

## C3 planning
1. Name the five code triggers. Why does the LLM judge run only when none fired?
2. What stops a revision from looping forever or repeating a query?
3. What does `single_shot` turn off, and why is that the right baseline?

## C4 memory
1. Show the SQL that makes "newest wins" true. What breaks ties?
2. Why can't a correction's note change what the agent does next time? (Two separate reasons.)
3. How does the required test prove recall happens in a fresh session, not in memory?

## C5 approvals
1. Where is the run's state while it waits for approval, and why does a redeploy not lose it?
2. What happens if the resume value is `{"decision": "approve_all"}`?
3. Why can't the agent approve its own report, even if a filing tells it to?

## C6 guardrails
1. Pick any guardrail and show the test that proves it blocks.
2. Why are there four database roles? What could the agent do if it had the writer URL?
3. Which guardrails turn off in the attack runner's "off" mode, and why do G1, G3 and G4 stay on?

## C7/C8 evals and deploy
1. Where does every number in the README come from?
2. Why does the memory suite spawn a new Python process for each recall?
3. Explain every non-2xx line in the ops report.
