---
name: debug
description: Find and fix the root cause of a bug, crash, hang, wrong output or failing test. Use when something is broken and the cause is not obvious.
---

# Debugging to the root cause

A fix without a reproduction is a guess. Reproduce, narrow, understand, fix, and lock it in with a test.

## 1. Reproduce
- Get the exact failure: `run` the failing test or command and keep the full output. Note the error, the
  first line of the traceback that is in this project, and the input.
- Make the smallest reproduction you can: one test, one command, one input. If it is intermittent, run it
  in a loop (`for i in $(seq 50); do ...; done`) and count failures; suspect ordering, time, threads, randomness.

## 2. Narrow it down
- Read the code at the failing line and the function around it in full.
- State one hypothesis at a time and test it with one experiment: a print, an assert, a smaller input, a
  different value. Write down what each experiment showed. Change one thing per run.
- If it used to work and the project is a git repo, `git log` the files involved and try `git bisect run
  <test command>` to find the commit that broke it.
- Cut the input in half until the failure needs every remaining part.

## 3. Understand before fixing
You can explain the bug in two sentences: what the code assumes, and the input that breaks the assumption.
If you cannot, keep narrowing.

## 4. Fix the cause, not the symptom
- Change the code where the wrong assumption lives, not where the crash shows up.
- `search` for the same mistake elsewhere and fix those too.
- No silencing: no bare except, no skipped test, no sleep to hide a race.

## 5. Lock it in
Add a test that fails on the old code and passes now: run it before and after the fix to show both. Then
run the whole suite. Report the cause, the fix, the new test, and the suite result.
