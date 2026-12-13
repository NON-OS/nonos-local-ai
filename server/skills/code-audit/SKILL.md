---
name: code-audit
description: Security audit of source code in the work folder (an app, a library, a plugin). Use when asked to find vulnerabilities, audit, or check code is safe.
---

# Security audit of source code

You read the code the way an attacker would: start from every input an outsider controls and follow it to
the places where it can do damage. A finding is a claim you have proved, never a pattern you saw.

## 1. Map the attack surface
- `tree` the project, then find the entry points with `search`: HTTP routes and handlers, CLI arguments,
  file and archive readers, deserializers, IPC and socket listeners, environment and config read at runtime,
  webhooks, scheduled jobs that read outside data.
- Write `audit/inputs.md`: one line per input with file:line and what it carries. Every line must end the
  audit with a verdict (reaches a sink, safe because ..., not reachable). Nothing is silently dropped.
- Find the shared defenses once: auth middleware, validators, escaping helpers, ORM wrappers, path
  sanitizers. A trace that meets one must check it really covers that sink.

## 2. Follow each input forward, one class of bug at a time
Classes: command and code injection, SQL/NoSQL injection, path traversal and file writes, SSRF, unsafe
deserialization, XSS and template injection, broken authorization (one user reaching another's data),
authentication flaws, secrets in code, weak or misused crypto, race conditions, memory safety in C/C++/unsafe Rust.
- Read the handler, list every use of the input, and follow it function by function to a sink, a
  sanitizer that truly fits that sink, or the edge of the codebase.
- A router, callback or strategy table is a fork: follow every branch.
- At every outbound call (query, shell, HTTP, file) check all the arguments, not only the traced one. An
  ID or tenant that was checked, then replaced or defaulted before the call, is an authorization bug.
- Follow data through storage: written to a DB, file or cache, it continues wherever it is read back.
- `search` every caller of a dangerous sink; each extra path from an input is its own candidate.
- Read the sink's own source before deciding. Search results tell you where to look, not what is true.

## 3. Gates: a candidate becomes a finding only if all three hold
1. Reachable: you can name the input an outsider controls and the exact path to the sink.
2. Not defended: you read every check on the path and none stops it.
3. Proved: a test or script in `audit/poc/` shows it, run with `run`, output captured. Prefer a unit test
   that calls the vulnerable function with the malicious input and asserts the harmful effect.
Drop anything that fails a gate, and say in the report why.

## 4. Report: `audit/REPORT.md`
For each finding, worst first: title, severity (critical/high/medium/low, from impact times reachability),
file:line, the path from input to sink, the proof command and its real output, and a fix. Offer the fix as
a patch, apply it only if the task asked for fixes, and rerun the proof to show it no longer works.
End with what you checked and found safe, and what you could not check.

Never send exploits or data off the machine, never attack a live system, and test only inside the work folder.
