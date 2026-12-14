<p align="center"><img src="assets/banner.png" alt="NØNOS LOCAL" width="100%"></p>

<p align="center">
<a href="https://github.com/NON-OS/nonos-local-ai/actions/workflows/ci.yml"><img src="https://github.com/NON-OS/nonos-local-ai/actions/workflows/ci.yml/badge.svg" alt="ci"></a>
<a href="formal/"><img src="https://img.shields.io/badge/safety%20rules-proved%20in%20Lean%204-000?labelColor=ff4fc8" alt="proved in Lean 4"></a>
<a href="https://github.com/NON-OS/nonos-local-ai/releases/latest"><img src="https://img.shields.io/github/v/release/NON-OS/nonos-local-ai?color=000&labelColor=ff4fc8" alt="release"></a>
<img src="https://img.shields.io/badge/runs%20on-127.0.0.1-000?labelColor=ff4fc8" alt="127.0.0.1 only">
</p>

<p align="center">
<b>Your own AI, on your own Mac, answering to nobody.</b><br>
Chat, a two-model council, and an agent that does real work in a locked folder.<br>
Everything listens on <code>127.0.0.1</code>. Web traffic goes out through Tor.
</p>

---

> **Why we are sharing this.** NØNOS LOCAL is a free tool from the NØNOS team, not NØNOS itself. NØNOS is our own operating system and its AI will work differently, inside its own controlled environment. We built this one so anyone with a Mac can feel the difference today: AI that runs on your machine, under your rules, in a sandbox you can read, against AI that runs on someone else's server under theirs.

## What this is

Most "run AI locally" guides stop at a chat window. This one goes further:

- **Uncensored models**, measured on an Apple M5 with 24 GB: a 35B for real work, a 9B for quick answers, and a 180B that is nearly three times bigger than the Mac's memory.
- **The NØNOS engine**, a patch to llama.cpp that reads a model's experts from the SSD 19 times faster than stock. On a 24 GB Mac the 68 GB 180B writes 16 to 19 tok/s on a cool Mac, holds 15 tok/s over a 1000-token answer, drops to 9 to 11 once the Mac is hot, and edits code at 19. On long answers that is 48% faster than current llama.cpp master, which has since added its own expert cache. It works with any GGUF mixture-of-experts model, and the expert cache sizes itself to your RAM.
- **Your models in any app.** Editors, scripts and chat apps can use them at `http://127.0.0.1:7777/v1`, the chat format most AI apps already speak.
- **Battery aware.** Live watts and battery in the sidebar, energy per token in the bench, and the model frees its memory when idle on battery.
- **A dashboard** in your browser in the NØNOS print style, with four themes: rosa, white, dark and black. Chat, live RAM and speed, model switching, Tor status.
- **First-run setup** that reads your Mac (chip, memory, free disk) and downloads only the models that fit, from 8 GB to 128 GB.
- **Council mode.** A fast uncensored model writes a draft, a stronger model checks it and writes the final answer.
- **An agent** that reads, edits, runs the tests and fixes what breaks, inside one folder you pick. The macOS kernel stops it from touching anything else, it gets no internet at all, for its commands or its web tool, unless you allow Tor, and one click undoes every change.
- **Prompt-injection defenses**: taint tracking, secret masking, an exfiltration guard on web fetches, and a poisoned-repo attack suite.
- **Safety rules proved in Lean 4.** The folder lock, the approval rules and the network rule are proved, and 6,301 generated cases check the Python agrees with the proofs.
- **Tor** for the parts that go online, with a live check that your exit really is Tor, and a **Tor only** lock that stops anything from going direct.
- **No accounts, no telemetry, no CDNs.** The dashboard is plain Python and one page of JavaScript. You can read all of it in an evening.

## Proved in Lean 4

The rules that keep the agent safe are written down and proved in [formal/](formal/), in plain Lean 4 with no `sorry` and an axiom audit in the build:

| Rule | Theorems |
|---|---|
| A path the agent may touch stays inside its folder, never in `~/.ssh`, keychains or other protected places, never a `.key`, `.pem` or `.seed` file, and `..` cannot climb out | `allowed_inside_root`, `allowed_not_protected`, `allowed_not_secret`, `dotdot_cannot_escape`, `string_prefix_trick_refused` |
| Once a task has read untrusted content, every command and edit needs your approval, whatever the auto setting | `taint_monotone`, `after_taint_mutating_needs_approval`, `manual_mode_needs_approval` |
| Agent commands can reach nothing on the network, or only the local Tor port | `off_empty`, `tor_singleton`, `non_loopback_never_allowed` |

A proof about a model is only as good as the model, so `tests/test_formal_diff.py` runs 6,301 generated cases (real symlinks, `..`, unicode, case tricks, random traces) through both the Lean model and the Python, and fails on any disagreement. CI does both on every push. [formal/README.md](formal/README.md) lists what is still trusted rather than proved.

```bash
cd formal && lake build && lake exe check
```

## The numbers

Measured on an Apple M5 with 24 GB (MacBook Air), macOS 26.6, on the charger. Speed is generated tokens per second; a token is about three quarters of a word.

| Model | Size in RAM | Speed | Uncensored | Good at |
|---|---:|---:|:---:|---|
| **Qwen4 35B-A3B Uncensored** (AtomicChat IQ2_XS + MTP) | 12.4 GB | **40 to 47 tok/s** | yes | the agent, code, reasoning |
| **DeepSeek V4 Pro → Qwen3.5 9B** (heretic, Q6_K) | ~8 GB | **17 tok/s** | yes | fast answers, council drafts |
| **Qwen3.8 Flash-Next 180B** (GSQ-RCO IQ2_XS, abliterated) on the NØNOS engine | 11 GB of 68 GB | **16 to 19 tok/s** cool, **15** over 1000 tokens, 9 to 11 hot, edits **19**, prompt **68 to 73** | yes | hard questions, long answers, the agent |

The 35B keeps its 11.5 GB lookup table on the SSD and reads only the rows it needs, so it fits in 24 GB. Qwen4's own multi-token prediction heads draft two tokens ahead, which took it from 37.9 to 47.1 tok/s in our runs.

Agent code edits are faster than chat: most of an edited file repeats the file the agent just read, so n-gram drafting copies those tokens instead of generating them. The 35B writes edits at **192 tok/s** (55 without it), with the same output. `scripts/bench.py` reproduces every number here and records the energy each token costs; `bench/results.jsonl` has our runs.

### The NØNOS engine: a 180B model on a 24 GB Mac

Qwen3.8 Flash-Next has 125B parameters in a mixture of experts plus a 51B n-gram table, and uses 6B of them per token. At 2 bits it is 68 GB, nearly three times this Mac's memory. The n-gram table stays on the SSD. The experts go through a cache in GPU memory, and on a miss stock llama.cpp copies the expert out of the memory-mapped file one page fault at a time.

We measured that path on the M5's SSD: 16 KB page faults, one at a time, give 0.22 GB/s. Large reads with four or more in flight give 6.9 GB/s. The [engine patch](engine/moe-fast-read.patch) reads missed experts with parallel direct reads straight into the cache, which on Apple Silicon is memory the GPU reads in place. It also keeps the experts out of the page cache, so they no longer crowd the cache out of RAM.

| Same model, same Mac, same command line | 300-word answer | 1000-token answer | Reading the prompt |
|---|---:|---:|---:|
| llama.cpp 1.1.1 release | 3.6 to 5.1 tok/s | | 2.5 tok/s |
| llama.cpp master, 13 December 2026 (its own expert cache) | 14.8 tok/s (13.2 to 16.0) | 10.2 tok/s (9.2 to 11.2) | 24 tok/s |
| NØNOS engine | **16.9 tok/s** (15.9 to 17.8), best **19.3** | **15.2 tok/s** (14.6 to 15.7) | **68 to 73 tok/s**, 30 s to the first token of 2053 |

The master and NØNOS rows come from rounds run in turn on one Mac, each started cool, with a 10 GB cache and the same MTP drafts. The 1000-token column is from a second session on full power; the first ran on a charger that gave only 17 W, under what the Mac draws, and measured 8.5 against 10.2. The best 300-word run and the prompt column are the current engine's one-command benchmark.

### In charts

Every bar and point below comes from the raw logs in [bench/2026-12-13](bench/2026-12-13): one M5 MacBook Air with 24 GB, the same model and the same command line for both engines. llama.cpp master ignores the draft settings a request asks for, so it drafts the same for every request. The 1000-token numbers are the average of two runs each, run in turn (master, NØNOS, master, NØNOS) from a cool start.

```mermaid
---
config:
  xyChart:
    width: 860
    height: 360
  themeVariables:
    xyChart:
      plotColorPalette: "#e0249a"
---
xychart-beta
    title "300-word answer, tokens per second (higher is better)"
    x-axis ["llama.cpp master, 13 Dec", "NØNOS engine"]
    y-axis "tok/s" 0 --> 20
    bar [14.8, 16.9]
```

```mermaid
---
config:
  xyChart:
    width: 860
    height: 360
  themeVariables:
    xyChart:
      plotColorPalette: "#e0249a"
---
xychart-beta
    title "1000-token answer, tokens per second, two runs each: +48%"
    x-axis ["llama.cpp master, 13 Dec", "NØNOS engine"]
    y-axis "tok/s" 0 --> 16
    bar [10.2, 15.2]
```

```mermaid
---
config:
  xyChart:
    width: 860
    height: 360
  themeVariables:
    xyChart:
      plotColorPalette: "#e0249a, #8e8e93"
---
xychart-beta
    title "Speed through one 1000-token answer, per 100 tokens (pink: NØNOS, grey: llama.cpp master)"
    x-axis "tokens written" [100, 200, 300, 400, 500, 600, 700, 800, 900]
    y-axis "tok/s" 0 --> 22
    line [11.3, 12.6, 16.0, 15.2, 20.4, 16.6, 17.7, 18.8, 17.3]
    line [11.2, 10.4, 9.9, 10.7, 12.6, 14.2, 11.3, 11.5, 10.6]
```

```mermaid
---
config:
  xyChart:
    width: 860
    height: 360
  themeVariables:
    xyChart:
      plotColorPalette: "#e0249a"
---
xychart-beta
    title "Seconds to the first word of a 2000-token prompt (lower is better)"
    x-axis ["llama.cpp master", "NØNOS, 8-token chunks", "NØNOS, 1024-token chunks"]
    y-axis "seconds" 0 --> 90
    bar [79.5, 79.4, 30.2]
```

### How a token is made

```mermaid
flowchart TD
    T([next token]) --> R[router picks 10 of 512 experts<br/>in each of 48 layers]
    R --> C{in the 10 GB<br/>GPU expert cache?}
    C -->|"hit, 90 to 93%"| G[GPU computes the cached experts]
    C -->|miss| P[parallel direct reads<br/>1 MiB pieces, no page cache]
    P --> S[(SSD<br/>68 GB of weights)]
    S -->|"up to 6.9 GB/s"| K[written straight into<br/>the cache slot]
    K --> G2[GPU computes the misses]
    G -. "split-phase: runs while<br/>the misses are read" .- P
    G --> O([token out])
    G2 --> O
    O -->|MTP head drafts<br/>3 to 6 tokens ahead| T
```

A prompt takes another path. A chunk of 1024 tokens uses nearly every expert of a layer, so the engine reads each needed expert once for the whole chunk, with the same parallel direct reads, instead of copying it out of the memory map one 16 KB page fault at a time.

```mermaid
sequenceDiagram
    participant P as prompt, 2053 tokens
    participant E as engine
    participant S as SSD
    participant G as GPU
    P->>E: chunk of 1024 tokens
    loop each of 48 layers
        E->>S: parallel direct reads of the experts the chunk uses
        S-->>E: about 0.7 GB at SSD speed
        E->>G: experts for 1024 tokens at once
    end
    Note over P,G: 80 s to the first word before, 30 s now
```

A fanless MacBook Air heats within a minute of writing, so the 1000-token answers and anything after the first minute run slower. After ten minutes of nonstop writing it holds 8.6 to 10.9 tok/s at 13 to 16 W. At the start it draws about 22 W, 2 joules per token for the whole Mac.

Six things took it from 3.6 to 16 to 18 on prose, 19 on code edits, and from 2.5 to 73 on prompt reading, each measured on its own:

1. **Parallel direct reads.** The fill reads missed experts at about 4.2 GB/s instead of 0.22, which took writing to 10.5 to 11.8 tok/s.
2. **A bigger expert cache, without Metal residency sets.** Going from a 6 GB to a 9 to 10 GB cache lifts the hit rate from 87% to 93%. With the same 9 GB cache, turning residency sets off took writing from 10.7 to 11.0 tok/s to 12.9 to 13.4. At 12 GB it drops back to 12 tok/s and at 14 GB the Mac swaps, so on 24 GB the cache is 10 GB; other Macs get theirs from their own RAM.
3. **The model's own MTP head drafts two tokens ahead**, and the 180B checks both in one pass: 16.1 to 16.4 tok/s, four runs out of four on the charger, temperature 0. With the chat's normal sampling (temperature 0.6) fewer drafts land and it writes at 13 to 15 tok/s.
4. **Split-phase experts.** When a layer's router picks its experts, the GPU computes the ones already in the cache while the SSD reads the missing ones, then computes those. Before, the GPU sat idle for every read. Each part reads the other's experts as zero, so the answers are bit-identical (checked by hash on every run): 16.8 to 18.3 tok/s on the same prompt. `LLAMA_MOE_SPLIT=0` turns it off.
5. **Draft settings per request.** Upstream llama.cpp ignores the draft length a request asks for, so one server drafted the same for chat and for code. The patch turns per-request length and confidence cutoff back on. Chat drafts three tokens ahead. The agent drafts six with a 0.7 cutoff, because an edited file repeats the file it just read and 99% of its drafts land: code edits went from 14.4 to **19.2 tok/s**, with the same answers, in three rounds run in turn on one server on a hot Mac. A cutoff does not help prose: it dropped a quarter of the drafts without making the answer faster.
6. **Big prompt chunks, read straight from the SSD.** A chunk of many tokens uses nearly every expert of a layer, so llama.cpp copies them all to the GPU, out of the memory-mapped model: on a model bigger than RAM that is a chain of 16 KB page faults at 0.2 GB/s. With 64-token chunks a prompt read at 3.9 tok/s. The engine had worked around it by reading prompts 8 tokens at a time through the expert cache, 26 tok/s. Now the copy for a big chunk is a set of parallel direct reads from the model file, the same reads the cache uses, so every expert is read once per 1024-token chunk at SSD speed: a 2052-token prompt went from 80 s to the first token to **28 s**, 26 to **73 tok/s**, measured on a hot Mac; generation speed did not change.

**Cache-aware routing, off by default.** The router picks 10 of 512 experts per token ([from the model file](bench/2026-12-13/model-facts.txt)), and many picks are close calls. With `LLAMA_MOE_ROUTE_BIAS=0.25` the engine scores experts already in the cache 25% higher before the pick, so a close call goes to an expert it already holds. The weights the chosen experts get stay unbiased. Measured on 4,096 tokens of text against the unbiased model, and in sessions run in turn on one Mac:

| Bias | Cache hits | Reads from the SSD | Perplexity | Same top token as unbiased | Speed on a hot Mac |
|---|---:|---:|---:|---:|---:|
| none | 90.0% | | 5.43 | | 10.0 tok/s |
| 0.25 | 93.3% | a third fewer | 5.40 | 91.6% | **10.6 tok/s (+7%)** |
| 0.5 | 94.6% | 46% fewer | 5.36 | 91.1% | no faster |

The text it predicts is as good, but about one token in twelve differs from the unbiased model's, so it stays off unless you ask for it: start the dashboard with `LLAMA_MOE_ROUTE_BIAS=0.25` in the environment. On a cool Mac it is not measured yet.

What did not help, so it is not in the patch:

- **Predicting the next layer's experts** and asking macOS to read them early, from co-occurrence counts and from running the next layer's router ahead. The guesses were right 5 to 28% of the time and the wasted reads slowed the real ones.
- **Long n-gram drafts.** On a dense model they make edits fly; here they sank an edit to 3.9 tok/s although every draft was accepted. Checking 64 drafted tokens at once touches hundreds of different experts per layer, and each miss is an SSD read. Capped at 6 they tie MTP on edits and cost prose a little. On a model bigger than memory, drafts must stay short.
- **Turning off the CPU's busy-waiting** for the GPU, and fewer CPU threads: 15.6 and 14.8 tok/s against 16.0.

`engine/build.sh` builds it (about five minutes, needs `brew install cmake ninja`). The expert cache is sized from your RAM, so bigger Macs keep more experts in memory and miss less.

**Your own models.** Nothing in the engine is specific to Qwen3.8: it serves any GGUF mixture-of-experts model whose experts do not fit in memory. Run it directly:

```bash
~/local-ai/engine/bin/llama-server -m your-moe-model.gguf --cpu-moe --moe-cache-mib 10240 -ub 8 -c 8192
```

`--cpu-moe` leaves the experts on the SSD, `--moe-cache-mib` sets the expert cache in GPU memory (about three quarters of your RAM minus 8 GB is a good start), and `-ub 8` turns on the small prompt chunks. To list it in the dashboard, copy the `qwen38fn` entry in `server/models.json` and change the path and file; `moe_cache` then sizes the cache from each Mac's RAM by itself.

**Measure your own Mac.** Every number above is from one 24 GB Apple M5. To measure yours, with the 180B and the engine installed:

```bash
~/local-ai/venv/bin/python scripts/bench_engine.py            # about 5 minutes
~/local-ai/venv/bin/python scripts/bench_engine.py --heat 10  # plus 10 minutes of nonstop writing
```

It starts the engine the way the dashboard does, then prints a table: the same 300-word answer three times, prompt reading and time to the first token at 128, 512 and 2048 tokens, a 1000-token answer with its slowest stretch, the whole Mac's watts and joules per token, and with `--heat`, the speed every half minute while the Mac warms up. It saves the result to `bench/`, naming your chip, RAM and macOS version and nothing else about the machine. If you run it on another Mac, [open an issue](https://github.com/NON-OS/nonos-local-ai/issues) with the table: 16 GB, 32 GB, 64 GB, M1 to M4 and Macs with fans are all unmeasured.

For scale: you read at about 5 words a second. Cloud models stream at 40 to 80. Groq and Cerebras chips do 500 and up.

## How it fits together

```mermaid
flowchart LR
    B[Browser<br/>127.0.0.1:7777] -->|chat, council, agent| D[nonos_local.py<br/>dashboard]
    D -->|one model at a time| M{Model backend<br/>127.0.0.1:8801}
    M --> Q[llama-server + MTP<br/>Qwen4 35B Uncensored]
    M --> L[llama-server<br/>DeepSeek 9B]
    M --> F[NØNOS engine + MTP<br/>Qwen3.8 180B]
    F -.->|experts on miss| S[(SSD<br/>68 GB)]
    D -->|tools| A[Agent sandbox<br/>~/local-ai/workspace]
    A -.->|sandbox-exec<br/>kernel jail| K[(macOS kernel)]
    D -->|web_fetch, Tor check| T[Tor<br/>127.0.0.1:9050] --> I((Internet))
```

24 GB holds one big model, not two. The dashboard keeps exactly one backend alive and swaps when you ask for another. A swap takes 20 to 60 seconds.

## Install

You need an Apple Silicon Mac on macOS 14 or later and [Homebrew](https://brew.sh). Disk depends on what fits your Mac: about 3 GB on an 8 GB Mac, 32 GB on a 24 GB one.

```bash
git clone https://github.com/NON-OS/nonos-local-ai.git
cd nonos-local-ai
scripts/install.sh        # runtimes, Tor, safety tests
scripts/setup.sh          # reads your Mac, shows what fits, downloads on your yes
nonos-local               # opens http://127.0.0.1:7777
```

`install.sh` installs Python 3.12, llama.cpp and Tor from Homebrew, and the LookAtMyQuant runtime pinned to a commit we read line by line. It then runs the safety tests and stops if any fail.

`scripts/setup.sh --dry-run` shows the plan without downloading. `--tor` downloads through Tor. Speeds marked `~` are estimates scaled from memory bandwidth; only our three models are measured. If you run one, [open an issue](https://github.com/NON-OS/nonos-local-ai/issues) with your chip, model and tok/s and we will put your number in.

## Using it

**Chat.** Pick a model on the left, type, Enter. The reasoning of thinking models folds away under REASONING. History is saved encrypted on your Mac, with the key in your keychain.

**Council.** The drafter writes, the dashboard unloads it, loads the judge, and the judge writes the final answer from the request and the draft. Slow because of the swap, and better than either model alone on questions with a right answer.

**Agent.** Give it a task and a project folder. It maps the project, reads, edits with exact replacements, runs the tests and fixes what fails. For new work it plans first, then builds a real project: a package named after the task, a `tests/` folder, a CLI with clear errors and exit codes, a README with real output. Before it reports DONE it rereads everything it wrote against a senior engineer's checklist, fixes what it finds and tests again. Each step shows live: what it is doing, the diff, the command output. **no asking** lets it work alone; the moment it reads anything from the web, or text that looks like an instruction, it asks you again for every command and edit. **undo** puts the folder back as it was. KILL ends it mid-step. You can type a message to it while it works, and it reads it at its next step.

**A brain for big tasks.** On anything longer than a couple of steps the agent writes a checklist and ticks it off as it goes, with a notes block for anything it must not forget; both stay in view even when old output is trimmed, so it holds the thread over a long job. It is autonomous past the old step limit: it extends itself and only asks to go on after a long run. Turn on **deep (180B)** and the fast 35B stays the driver while the 180B is swapped in for the two moments that need real thought, a step it is stuck on and the final review, then back to the 35B. Every job is saved on your Mac, so a dashboard restart keeps the whole history, not just a reload.

**Skills.** The agent loads a method when a task calls for one: a security audit of source code that only reports what it proves with a test, code review, checking third-party code before it runs, finding the bug a patch fixed, static triage of a binary with the tools on your Mac, debugging to the root cause, tests that catch bugs, measured performance work, and evidence for every claim in a report. Only their names sit in its instructions, so a long method costs context only in the jobs that use it. Add your own as `~/local-ai/skills/<name>/SKILL.md`: a `name`, a one-line `description` of when to use it, then the method.

**Long jobs.** The 180B now has 32K tokens of context (only 12 of its 48 layers keep a KV cache, so the whole context costs 1.14 GiB, as the engine logs it at load: [context-32k.log](bench/2026-12-13/context-32k.log)). Near the limit the agent asks the engine for the exact length of the next request and trims old tool output to fit; if the engine still refuses, it trims to what the engine counted and asks again. A long job no longer ends with "exceeds the available context size", and the model is never restarted for it.

```mermaid
flowchart TD
    U([task + project folder]) --> K{matches a skill?}
    K -->|yes| L[load the skill's method]
    K -->|no| PL[plan]
    L --> PL
    PL --> F[fit the conversation:<br/>exact token count from the engine,<br/>trim old tool output]
    F --> M[180B decides the next step]
    M -->|tool call| X[read, search, edit, run tests<br/>inside the locked folder]
    X -->|result| F
    M -->|engine says too long| F
    M -->|"DONE:"| RV[self-review against a checklist]
    RV -->|finds a problem| F
    RV -->|clean| D([report with proof, undo available])
```

Real runs. "Build a CLI that converts CSV to JSON, with tests" on the 35B: a `csv2json` package with 27 tests, verified on a real file, and a self-review that fixed a broken build setting and a crash on non-UTF-8 input, in 7 minutes. "The tests fail, find and fix the bugs": Qwen4 35B fixed six bugs in 9 steps and 37 seconds. Qwen3.8 180B found the three bugs in a token-bucket rate limiter in 2 minutes without touching the tests. Every test passing in both.

```mermaid
sequenceDiagram
    participant You
    participant Agent
    participant Model
    participant Sandbox
    You->>Agent: task
    loop until done or 60 steps
        Agent->>Model: history + tool results
        Model-->>Agent: tool call or final report
        Agent->>You: approve? (unless auto)
        You-->>Agent: allow / refuse
        Agent->>Sandbox: run inside sandbox-exec
        Sandbox-->>Agent: output
    end
    Agent-->>You: report
```


## Safety

The agent can run shell commands and read untrusted text, so it is fenced in layers. Details and the threat model are in [docs/SAFETY.md](docs/SAFETY.md).

1. **Kernel sandbox.** Every command runs under `sandbox-exec`. Writes outside the workspace fail in the kernel; reads of `~/.ssh`, `~/.gnupg`, keychains, browser profiles, Mail and Messages fail too. Add your own folders with `NONOS_LOCAL_PROTECT`. A command that slips past the text filter still hits this wall.
2. **Command filter.** `sudo`, disk and boot tools, `launchctl`, `curl | sh`, key files and more are refused before they run.
3. **No network unless you pick Tor.** The kernel profile denies every outbound connection from commands, and the web tool refuses to run. Pick "tor" and commands may reach only the Tor port on 127.0.0.1, and web pages come through Tor, never direct.
4. **Taint.** After a web fetch, or after reading text that looks like an instruction, every command and edit needs your click again, even in no-asking mode.
5. **Fenced content.** Tool output reaches the model marked as untrusted data, with secrets (keys, tokens, JWTs, passwords) masked first.
6. **Exfiltration guard.** Web fetches to private addresses, or carrying long encoded strings or text the agent read from your files, are refused.
7. **Proofs.** [formal/](formal/) proves the path, approval and network rules in Lean 4 and checks them against the Python on thousands of cases. The proofs cover a model of the policy; [formal/README.md](formal/README.md) says exactly what is trusted.

The dashboard refuses any request whose Host or Origin is not `127.0.0.1` or `localhost`, so a web page you visit cannot drive it. `nonos-local test` runs the 150 tests, including an attack suite built on a poisoned repository.

Model files: only `.safetensors`, `.gguf` and raw tables that are memory-mapped, never pickles. `get-models.sh` deletes anything that could carry code.

## Tor

With Tor on, the chat link reader, the agent's web tool and the exit check go through `127.0.0.1:9050`, with DNS resolved by Tor. Every chat request and agent task gets its own circuit (stream isolation), so one task cannot be linked to another. If Tor is on but not running, the dashboard refuses to fetch rather than going direct.

The Tor panel shows the exit, and **leak test** proves in one click that the exit is Tor and that sandboxed commands cannot reach the internet, loopback or DNS directly. **new identity** asks Tor for fresh circuits. Build progress and exit country need Tor's control port (`ControlPort 9051` and `CookieAuthentication 1` in torrc).

**Tor only** (a switch in the Tor panel) locks it: the Tor switch cannot be turned off, nothing the dashboard sends goes direct, and `get-models.sh` and `engine/build.sh` download through Tor. Models never touch the network at all; each signed receipt records the sockets the model process held while it answered.

`get-models.sh --tor` downloads through Tor too. Hugging Face often rate-limits Tor exits, in which case it says so and you decide.

## Honest limits

- **It is not Opus.** These are 9 to 180 billion parameter models, the largest at 2 bits. They are good company for everyday code, writing, research and private questions. On hard systems work (kernels, unsafe Rust, concurrency) they make mistakes a frontier model would not. Check their work.
- **Speed is memory bound.** The M5's memory bandwidth sets the ceiling, not the software. More GB/s, more tokens.
- **Bigger than RAM has a cost.** The 180B writes at 16 to 18 tok/s on a cool Mac and 9 to 11 once it is hot, under half the 35B, because some of the experts it needs still come from the SSD on each token. It runs hot on long tasks, and the agent rests between steps when macOS reports heat. The 35B stays the default.
- **The engine is a patch, not upstream.** It is written for llama.cpp 1.1.1 and Apple Silicon. Other systems fall back to the stock path. llama.cpp master now has an expert cache and direct reads of its own; the engine is 14 to 20% ahead of it on this Mac, and porting the patch onto master is under way.

## Docs

- [docs/GUIDE.md](docs/GUIDE.md): the full tutorial, from zero to a working setup, with what to pick for 8, 16, 24, 32, 64 and 128 GB Macs.
- [docs/SAFETY.md](docs/SAFETY.md): what the agent can and cannot touch, how the files were checked, the threat model.
- [docs/API.md](docs/API.md): the dashboard's HTTP API, for scripts and other tools.

## Credits

Built on [MLX](https://github.com/ml-explore/mlx), [llama.cpp](https://github.com/ggml-org/llama.cpp), [LookAtMyQuant](https://github.com/ShinMegamiBoson/lookatmyquant) and [Tor](https://www.torproject.org). Models by Qwen and DeepSeek, quantized and modified by the people named on each model card.

MIT license. See [LICENSE](LICENSE).
