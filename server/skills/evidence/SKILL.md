---
name: evidence
description: How to back every claim in a report with proof. Use when writing any report, finding, benchmark result or "it works" statement.
---

# Evidence

Every claim in your final report must point at something the user can check. If you cannot prove it, say
it is unproven.

## Rules
1. A claim about code cites file:line, and you read that line in this job.
2. A claim about behaviour cites a command you ran with `run` and its real output, copied, not retyped.
   Show the exit code when it matters.
3. A number (speed, size, count, coverage) comes from a measurement you ran here, with the command, the
   input and the machine conditions. Run it at least three times if it varies, and give the range.
4. "Fixed" means: the proof failed before the change and passes after it, both runs shown.
5. Separate what you proved from what you believe. Use the words "proved", "likely" and "not checked".
6. Never invent output, file contents, versions, CVE numbers, URLs or people. If you did not see it, it is
   not in the report.
7. Keep the proof files (tests, scripts, logs) in the work folder and name them in the report, so the user
   can rerun them.

## Report shape
- Summary: one paragraph, what is true now.
- Findings or changes: each with its proof (file:line, command, output).
- What you checked and found fine.
- What you could not check, and why.
