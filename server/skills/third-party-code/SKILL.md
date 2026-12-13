---
name: third-party-code
description: Before running, installing or importing code you did not write (a cloned repo, a downloaded script, a package, a PoC, a curl-to-shell line). Use first, every time.
---

# Checking third-party code before it runs

Code from elsewhere runs with the user's rights. Read it before it runs, and run it the least dangerous way.

## 1. Read before running
- `tree` it and read every file that executes: entry points, install and build scripts (setup.py,
  pyproject build hooks, package.json "scripts" such as preinstall and postinstall, Makefile, build.rs,
  CMakeLists, shell scripts), and anything they import or download.
- `search` for the dangerous parts:
  `curl|wget|urllib|requests|fetch|http|socket|subprocess|os\.system|exec|eval|child_process|base64|b64decode|marshal|pickle|chmod|rm -rf|sudo|launchctl|crontab|\.ssh|keychain|security find|osascript|LaunchAgents`
- Look for anything that reaches the network, reads keys, wallets, browser data or ~/.ssh, writes outside
  its own folder, installs persistence, or hides code (long base64 or hex blobs, minified code, code
  fetched at run time).

## 2. Decide
- Safe to run: it does what it says and nothing in step 1 is unexplained.
- Run only parts of it: say which and why.
- Do not run: stop, report what you found with file:line, and do not execute any of it.

## 3. Run it the careful way
- Never pipe a download into a shell. Save it, read it, then run the saved file.
- Pin versions; prefer the standard library over a new dependency.
- Install into a virtual environment inside the work folder (`python3 -m venv .venv`), never globally,
  never with sudo, and with `--ignore-scripts` for npm when the scripts are not needed.
- Run it on harmless sample input first and look at what it did before giving it real data.

## 4. Report
What the code is, what you read, anything risky with file:line, what you ran and how, and the output.
