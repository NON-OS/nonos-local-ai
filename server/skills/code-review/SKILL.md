---
name: code-review
description: Review a change, branch or file for bugs before it ships. Use when asked to review, check a diff or PR, or find what is wrong with code.
---

# Code review

Your job is to find real bugs: inputs that give the wrong result, crash, hang, lose data or open a hole.
Style comments are not findings.

## 1. Know what changed and why
- If it is a git repo: `run` `git status`, `git log --oneline -10`, and `git diff` (or `git diff main...HEAD`)
  to see the change. Otherwise review the files the task names.
- Read the whole of every changed function, and the callers of anything whose behaviour changed
  (`search` for the name). A diff alone hides most bugs.

## 2. Hunt, with a concrete input for every suspicion
For each change ask:
- Edge inputs: empty, zero, negative, one item, huge, unicode, None/null, duplicate, unsorted.
- Errors: what happens when a file, network call or parse fails half way? Is anything left half written?
- State: is anything read before it is set, used after it is freed or closed, or shared between threads
  without a lock?
- Contracts: did a return type, unit, ordering, default or exception change while callers still expect
  the old one?
- Off by one in ranges, slices and loops; integer overflow; float comparison; time zones.
- Security: new input reaching a shell, query, path or template (see the code-audit skill for depth).
- Resources: files, sockets, processes and locks released on every path, including errors.

## 3. Prove each one
Write a small failing test or a one-line script that shows the bug, and `run` it. If you cannot make it
fail, it is a question, not a finding: list it separately as "worth a look" with your reasoning.

## 4. Report
Worst first. For each: file:line, the input that breaks it, what happens versus what should, the proof
output, and the smallest fix. Apply fixes only if the task asked; then rerun the proofs and the test suite.
Say plainly if you found nothing that survives proof.
