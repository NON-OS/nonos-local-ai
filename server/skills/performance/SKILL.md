---
name: performance
description: Make code faster or lighter with measurements, not guesses. Use when asked to speed something up, cut memory, or find why it is slow.
---

# Performance work

Measure, find the one place that matters, change it, measure again. Keep every number.

## 1. A benchmark you trust
- A command that runs the slow case on realistic input and prints the time: `run` `/usr/bin/time -l <cmd>`
  (wall time and peak memory on macOS) or a small script with `time.perf_counter()`.
- Run it 5 times; report the median and the spread. If the spread is over 10%, fix the noise first (other
  load, caching, input size) before trusting any change.
- Save the output of the current code as the reference answer: a faster wrong program is not faster.

## 2. Find where the time goes
- Python: `python3 -m cProfile -s cumulative <script> | head -40`.
- Native code on macOS: `sample <pid> 5` while it runs, or build with symbols and time the parts.
- Look for the usual causes first: work repeated inside a loop, quadratic algorithms on growing input,
  many small reads or writes, a query or allocation per item, data converted back and forth, a lock held
  around slow work.

## 3. Change one thing
Fix the biggest cost first. Prefer a better algorithm or data structure, batching, and caching repeated
work over micro-tweaks. Keep the code clear.

## 4. Measure again, and check the answer
Same benchmark, same 5 runs. Compare the output with the saved reference. Keep the change only if it is
faster beyond the noise and the answer is identical.

## 5. Report
A table: before and after for each change (median and spread, memory), the profile line that pointed to it,
and the check that the output is unchanged. Changes that did not help are worth listing too.
