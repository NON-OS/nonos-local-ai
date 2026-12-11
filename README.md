<p align="center"><img src="assets/banner.svg" alt="NØNOS LOCAL" width="100%"></p>

<p align="center">
<b>Your own AI, on your own Mac, answering to nobody.</b><br>
Chat, a two-model council, and an agent that does real work in a locked folder.<br>
Everything listens on <code>127.0.0.1</code>. Web traffic goes out through Tor.
</p>

---

> **Why we are sharing this.** NØNOS LOCAL is a free tool from the NØNOS team, not NØNOS itself. NØNOS is our own operating system and its AI will work differently, inside its own controlled environment. We built this one so anyone with a Mac can feel the difference today: AI that runs on your machine, under your rules, in a sandbox you can read, against AI that runs on someone else's server under theirs.

## What this is

Most "run AI locally" guides stop at a chat window. This one goes further:

- **Three models**, each picked for a job, all measured on a 24 GB MacBook Air M5.
- **A dashboard** in your browser: chat, live RAM and speed, model switching, Tor status.
- **Council mode.** A fast uncensored model writes a draft, a stronger model checks it and writes the final answer.
- **An agent** that reads, writes, builds and tests inside one folder. The macOS kernel sandbox stops it from touching anything else.
- **Tor** for the parts that go online, with a live check that your exit really is Tor.
- **No accounts, no telemetry, no CDNs.** The dashboard is plain Python and one page of JavaScript. You can read all of it in an evening.

## The numbers

Measured on a MacBook Air M5, 24 GB, macOS 26.6. Speed is generated tokens per second; a token is about three quarters of a word.

| Model | Size in RAM | Speed | Uncensored | Good at |
|---|---:|---:|:---:|---|
| **Qwen4 35B-A3B** (LookAtMyQuant 14.7 GB) | 16.2 GB | **24 tok/s** | no | reasoning, code, long answers |
| **DeepSeek V4 Pro → Qwen3.5 9B** (heretic, Q6_K) | ~8 GB | **17 tok/s** | yes | fast answers, drafts, anything |
| **Qwen3.8 27B** (abliterated, MLX MXFP4) | 14.7 GB | 9 tok/s | yes | steady uncensored reasoning |

For scale: you read at about 5 words a second. Cloud models stream at 40 to 80. Groq and Cerebras chips do 500 and up.

## How it fits together

```mermaid
flowchart LR
    B[Browser<br/>127.0.0.1:7777] -->|chat, council, agent| D[nonos_local.py<br/>dashboard]
    D -->|one model at a time| M{Model backend<br/>127.0.0.1:8801}
    M --> Q[lamq serve<br/>Qwen4 35B]
    M --> L[llama-server<br/>DeepSeek 9B]
    M --> X[mlx_lm.server<br/>Qwen3.8 27B]
    D -->|tools| A[Agent sandbox<br/>~/local-ai/workspace]
    A -.->|sandbox-exec<br/>kernel jail| K[(macOS kernel)]
    D -->|web_fetch, Tor check| T[Tor<br/>127.0.0.1:9050] --> I((Internet))
```

24 GB holds one big model, not two. The dashboard keeps exactly one backend alive and swaps when you ask for another. A swap takes 20 to 60 seconds.

## Install

You need an Apple Silicon Mac, [Homebrew](https://brew.sh), and about 45 GB free.

```bash
git clone https://github.com/NON-OS/nonos-local-ai.git
cd nonos-local-ai
scripts/install.sh        # runtimes, Tor, safety tests
scripts/get-models.sh     # about 41 GB of weights
nonos-local               # opens http://127.0.0.1:7777
```

`install.sh` installs Python 3.12, llama.cpp and Tor from Homebrew, and the LookAtMyQuant runtime pinned to a commit we read line by line. It then runs the safety tests and stops if any fail.

Want one model only? `scripts/get-models.sh deepseek` gets the 7 GB one.

## Using it

**Chat.** Pick a model on the left, type, Enter. The reasoning of thinking models folds away under REASONING. History stays in your browser.

**Council.** The drafter writes, the dashboard unloads it, loads the judge, and the judge writes the final answer from the request and the draft. Slow because of the swap, and better than either model alone on questions with a right answer.

**Agent.** Give it a task. It loops: look, change, run, check, until it reports back. With approval on (the default), every command, file write and web fetch waits for your click. The red KILL button ends it mid-step.

```mermaid
sequenceDiagram
    participant You
    participant Agent
    participant Model
    participant Sandbox
    You->>Agent: task
    loop until done or 30 steps
        Agent->>Model: history + tool results
        Model-->>Agent: tool call or final report
        Agent->>You: approve? (unless auto)
        You-->>Agent: allow / refuse
        Agent->>Sandbox: run inside sandbox-exec
        Sandbox-->>Agent: output
    end
    Agent-->>You: report
```

Real run, Qwen4, auto mode, task "write primes.py and run it": three steps, 73 seconds, correct output.

## Safety

The agent can run shell commands, so it is fenced three ways. Details and the threat model are in [docs/SAFETY.md](docs/SAFETY.md).

1. **Kernel sandbox.** Every command runs under `sandbox-exec`. Writes outside the workspace fail in the kernel; reads of `~/.ssh`, `~/.gnupg`, keychains, browser profiles, Mail and Messages fail too. Add your own folders with `NONOS_LOCAL_PROTECT`. A command that slips past the text filter still hits this wall.
2. **Command filter.** `sudo`, disk and boot tools, `launchctl`, `curl | sh`, key files and more are refused before they run.
3. **Your click.** Approval mode is on by default.

The dashboard refuses any request whose Host or Origin is not `127.0.0.1` or `localhost`, so a web page you visit cannot drive it. `nonos-local test` runs the 16 safety tests.

Model files: only `.safetensors`, `.gguf` and raw tables that are memory-mapped, never pickles. `get-models.sh` deletes anything that could carry code.

## Tor

With Tor on, the agent's web tool and the exit check go through `127.0.0.1:9050`. If Tor is on but not running, the dashboard refuses to fetch rather than quietly going direct. The **check exit** button asks `check.torproject.org` and shows the exit IP in green when it is a Tor node.

`get-models.sh --tor` downloads through Tor too. Hugging Face often rate-limits Tor exits, in which case it says so and you decide.

## Honest limits

- **It is not Opus.** These are 9 to 35 billion parameter models. They are good company for everyday code, writing, research and private questions. On hard systems work (kernels, unsafe Rust, concurrency) they make mistakes a frontier model would not. Check their work.
- **Speed is memory bound.** The M5's memory bandwidth sets the ceiling, not the software. More GB/s, more tokens.
- **Huge models on small RAM exist, slowly.** Streaming experts from SSD runs 284B to 750B models on 24 GB at around one token a second. Fine for one hard question, too slow for an agent. See [docs/GUIDE.md](docs/GUIDE.md#bigger-than-ram).

## Docs

- [docs/GUIDE.md](docs/GUIDE.md): the full tutorial, from zero to a working setup, with what to pick for 8, 16, 24, 32, 64 and 128 GB Macs.
- [docs/SAFETY.md](docs/SAFETY.md): what the agent can and cannot touch, how the files were checked, the threat model.
- [docs/API.md](docs/API.md): the dashboard's HTTP API, for scripts and other tools.

## Credits

Built on [MLX](https://github.com/ml-explore/mlx), [llama.cpp](https://github.com/ggml-org/llama.cpp), [LookAtMyQuant](https://github.com/ShinMegamiBoson/lookatmyquant) and [Tor](https://www.torproject.org). Models by Qwen and DeepSeek, quantized and modified by the people named on each model card.

MIT license. See [LICENSE](LICENSE).
