---
name: tests
description: Write tests that catch real bugs, for new or existing code. Use when asked to add tests, raise coverage, or make code safe to change.
---

# Tests that catch bugs

A good test fails when the code is wrong. Write tests from the behaviour the code promises, not from the
code you are looking at.

## 1. Learn the project's way
`search` for existing tests and copy their runner, layout and style (unittest, pytest, cargo test, npm test,
go test). Run the suite first and note what already passes or fails.

## 2. List the behaviours
For each public function or command: what it promises for normal input, for each edge (empty, one, many,
huge, zero, negative, unicode, duplicate, unsorted, None/null), and for each error (bad input, missing file,
permission denied, network down, partial write). Each line of the list becomes a test with a name that says
the behaviour, e.g. `test_empty_input_returns_empty_list`.

## 3. Write them well
- One behaviour per test; arrange, act, assert.
- Assert exact results, not just "no exception". Check error messages and exit codes for CLIs.
- No network, no real home folder, no fixed sleeps: use temp folders and fakes.
- Deterministic: fixed seeds, fixed clocks, sorted outputs.
- Property checks where they fit: round trips (decode(encode(x)) == x), invariants (sorted output stays the
  same length), comparison with a slow simple version on random inputs.

## 4. Prove they bite
For two or three key tests, break the code on purpose (flip a comparison, drop a check), run, see the test
fail, then undo it. Report which tests you checked this way.

## 5. Finish
Run the whole suite. Report the tests added, what they cover, the run output, and any bug they found.
