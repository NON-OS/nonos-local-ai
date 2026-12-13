---
name: patch-diff
description: Find the bug a fix repaired by comparing two versions (a security release, a backport, a commit), and prove it on the old version. Use for "what did this patch fix" or checking that a fix is complete.
---

# Patch diffing

A security fix shows exactly where the bug was. Compare the vulnerable and the fixed version, work out the
bug, prove it on the old one, and check the fix closes every path.

## 1. Get both versions into the work folder
- A git repo: `run` `git log --oneline` to find the fix commit (search messages for CVE ids, "security",
  "overflow", "sanitize", "validate", "bounds"), then `git diff <fix>^ <fix>`.
- Two release folders or archives: `run` `diff -ru old/ new/` and ignore version bumps, docs and tests at
  first (the changed tests are useful later: they often encode the attack).

## 2. Read the security-relevant hunks
Look for added checks: bounds and length checks, null checks, integer overflow guards, path normalisation,
escaping, permission checks, locks, size limits, changed default settings, removed features.
For each added check, write down the input it now rejects. That input is the candidate bug on the old version.

## 3. Reach it from outside
`search` the callers of the patched function in the old version until you reach an input an outsider can
control. Note the path, file:line by file:line.

## 4. Prove it on the old version only
Write a test or small program in `patchdiff/poc/` that sends that input to the old code and shows the bad
effect (crash, wrong access, out of bounds read caught by a sanitizer, injected command). `run` it against old
(fails as expected) and against new (blocked). Both outputs go in the report. Build C/C++ with
`-fsanitize=address,undefined` to make memory bugs visible.

## 5. Check the fix is complete
`search` the new version for the same pattern elsewhere: other callers that skip the new check, sibling
functions with the same flaw, other entry points to the same sink. An incomplete fix is a finding of its own.

## 6. Report: `patchdiff/REPORT.md`
The bug in one paragraph, the path from input to flaw, both proof outputs, whether the fix is complete,
and what you would add. Everything stays local: no testing of live systems.
