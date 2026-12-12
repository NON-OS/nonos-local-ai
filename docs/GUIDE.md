# The guide: fast local AI on a Mac

This is the long version. The README gets you running; this explains why each choice was made, so you can make your own when the models change next month.

- [1. How a Mac runs a model](#1-how-a-mac-runs-a-model)
- [2. What fits in your RAM](#2-what-fits-in-your-ram)
- [3. Runtimes: MLX, llama.cpp, LookAtMyQuant](#3-runtimes)
- [4. Picking models, and checking them](#4-picking-models)
- [5. Uncensored models](#5-uncensored-models)
- [6. Step by step setup](#6-step-by-step)
- [7. Making it faster](#7-making-it-faster)
- [8. Bigger than RAM](#bigger-than-ram)
- [9. Agents](#9-agents)
- [10. Troubleshooting](#10-troubleshooting)

---

## 1. How a Mac runs a model

Apple Silicon has one pool of memory shared by the CPU and the GPU. A model's weights sit in that pool and the GPU reads all of them (or, for a mixture of experts, the active part) for every token it writes. So two numbers decide everything:

- **Size of the weights** decides whether it fits.
- **Memory bandwidth** divided by **bytes read per token** decides how fast it goes.

```mermaid
flowchart LR
    W[Weights in unified memory] -->|read every token| G[GPU]
    G --> T[one token]
    T -->|appended to context| G
```

A dense 27B model at about 4.5 bits per weight is roughly 15 GB, all read for every token. A 35B mixture-of-experts model with 3B active reads only a fraction per token, which is why Qwen4 35B-A3B beats the dense Qwen3.8 27B on speed (24 vs 9 tok/s here) while being smarter.

**Leave headroom.** macOS, the browser and your editor need memory too. Past about 75 percent of RAM in weights, the Mac starts compressing and swapping and everything slows, the model included. On 24 GB, treat 16 GB as the ceiling for weights plus context.

## 2. What fits in your RAM

`scripts/setup.sh` does this sizing for you. It reads the chip, memory, macOS version and free disk, then offers only the models that fit:

```bash
scripts/setup.sh --dry-run    # show the plan, download nothing
scripts/setup.sh              # same, then asks before downloading
```

The rules it follows:

- **One model is loaded at a time**, so only the biggest one has to fit. It must leave 6 GB for macOS and your apps (3 GB on an 8 GB Mac).
- **Disk keeps 10 GB free** after all downloads. Models you already have cost nothing.
- **Two models at most**: a main one for the agent and code, and a fast one for quick answers and council drafts.
- **Apple Silicon and macOS 14 or newer.** Intel Macs are refused, and so is macOS older than 14, the oldest version we support with current llama.cpp. The minimum is `min_macos` in `server/catalog.json`.

What it picks, all uncensored GGUF files from Hugging Face:

| Mac | Main model | Fast model | Download |
|---:|---|---|---:|
| 8 GB | DeepSeek 4B Q4_K_M (3.5 GB in RAM) | none | 2.8 GB |
| 16 or 18 GB | DeepSeek 9B Q6_K (8.0 GB) | DeepSeek 4B Q4_K_M | 10.3 GB |
| 24 GB | **This repo's setup**: Qwen4 35B-A3B IQ2_XS (13.9 GB) | DeepSeek 9B Q6_K | 31.8 GB |
| 32 GB | Qwen4 35B-A3B Q4_K_M (25.7 GB) | DeepSeek 9B Q6_K | 46.1 GB |
| 36 GB | Qwen4 35B-A3B Q5_K_M (29.5 GB) | DeepSeek 9B Q6_K | 51.2 GB |
| 48 GB and up | Qwen4 35B-A3B Q8_0 (39.4 GB) | DeepSeek 9B Q6_K | 67.6 GB |

RAM figures include a 32k context. Every Qwen4 build comes in two files: the model, and an 11.5 to 21.8 GB lookup table that stays on the SSD and is read a row at a time, so it counts toward disk but not RAM.

Speeds were measured on a 24 GB Apple M5 for Qwen4 IQ2_XS (47 tok/s), DeepSeek 9B Q6_K (17 tok/s) and Qwen3.8 Flash-Next 180B on the NØNOS engine (18 tok/s). The rest are estimates: scaled by the bytes each token reads, then by your chip's memory bandwidth. A Max or Ultra chip runs the same file two to five times faster than a base chip.

Not in the plan, for later: DeepSeek V4 Flash with [ds4](https://github.com/antirez/ds4) at q2 needs 128 GB, q4 needs 256 GB, by its author's numbers.

To see the whole list, with what fits and why the rest does not: `python3 server/setup_plan.py plan`. The models, file sizes and checksums are in `server/catalog.json`.

## 3. Runtimes

Three runtimes, all free, all open source:

- **[MLX](https://github.com/ml-explore/mlx)** is Apple's own array framework. `mlx-lm` runs most Hugging Face models converted to MLX format. Usually the fastest for dense models on a Mac.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)** runs GGUF files, which is the format most quantizers publish. Install it with `brew install llama.cpp`. Its `llama-server` has a decent chat page built in.
- **[LookAtMyQuant](https://github.com/ShinMegamiBoson/lookatmyquant)** is a quantization compiler plus an MLX runtime. It measures how much each piece of a model can be squeezed before the output drifts, then gives each piece its own bit width. That is how Qwen4 35B, 69 GB at full precision, runs in 14.7 GB here while scoring within a couple of points of the original on the author's reasoning benchmark.

## 4. Picking models

Downloads per month say what people use, not what is good. Before you download weights:

1. **Read the model card.** Who made it, from which base, how it was changed, and which runtime it needs.
2. **Look at the file list.** You want `.safetensors` or `.gguf`. Walk away from `.bin`, `.pt`, `.pth` or `.pkl` weights (Python pickles can run code on load) and from anything that asks for `trust_remote_code`.
3. **If it needs its own runtime, read the runtime.** Search it for network calls, `subprocess`, `eval`, `exec`, `pickle` and `torch.load`, and find out what each hit is for. [SAFETY.md](SAFETY.md) shows what we found in LookAtMyQuant.
4. **Pin it.** Install a runtime from a commit hash, not from `main`, so the code you read is the code you run.

## 5. Uncensored models

"Abliterated" and "heretic" models have had the direction in their weights that produces refusals found and removed. No retraining; the rest of the model stays as it was. Two things follow:

- They answer what the base model would have refused. What you do with that is on you.
- They lose a little sharpness. Usually small, sometimes not. Compare on your own tasks.

The uncensored picks here: [DeepSeek V4 Pro distilled into Qwen3.5 9B, heretic](https://huggingface.co/mradermacher/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic-GGUF) and [Qwen3.8 27B abliterated, MLX](https://huggingface.co/Shiftedx/Qwen3.8-27B-Abliterated-MLX-MXFP4). Qwen4 35B has uncensored builds too, but none in a LookAtMyQuant package yet, and the plain ones are 22 GB at the smallest, too big for 24 GB.

## 6. Step by step

```bash
# 1. Homebrew, if you do not have it: https://brew.sh

# 2. This repo
git clone https://github.com/NON-OS/nonos-local-ai.git
cd nonos-local-ai

# 3. Runtimes and Tor. Runs the safety tests at the end.
scripts/install.sh

# 4. Weights. All three is about 41 GB; or name one.
scripts/get-models.sh
scripts/get-models.sh deepseek

# 5. Go
nonos-local
```

Everything lives in `~/local-ai`: the Python environment, the models, the agent's workspace and the logs. Set `NONOS_LOCAL_HOME` to put it somewhere else.

Without the dashboard, each runtime works on its own:

```bash
# Qwen4 in the terminal
~/local-ai/venv/bin/lamq chat ~/local-ai/models/qwen4-35b-lamq-14.7gb

# DeepSeek 9B with llama.cpp's chat page
llama-server -m ~/local-ai/models/deepseek-distill-9b-uncensored/*.gguf -ngl 99 -c 32768

# Qwen3.8 27B with MLX
~/local-ai/venv/bin/mlx_lm.chat --model ~/local-ai/models/qwen38-27b-abliterated-mlx
```

All three servers speak the OpenAI chat API, so any tool that lets you set a base URL can use them.

## 7. Making it faster

- **Close what you do not need.** A browser with 40 tabs can take 4 GB. That memory comes out of the model's share.
- **Lower reasoning effort.** Thinking models spend tokens before they answer. `lamq serve` defaults to medium; high is slower and better on hard problems.
- **Keep the model loaded.** Loading costs 20 to 60 seconds. The dashboard keeps one model warm until you swap.
- **Use the right size.** The 9B answers in a quarter of the time of the 35B. Use the big one when the question deserves it.
- **Speculative decoding is not always a win.** LookAtMyQuant ships a small drafter for Qwen4. On our M5 Air it cut speed from 24 to 15 tok/s, so it is off. On chips with more bandwidth the result may differ.

## Bigger than RAM

A mixture-of-experts model only uses a few experts per token. Several projects keep the shared parts in RAM and read the chosen experts from the SSD as needed:

- [mlx-moe](https://github.com/mu-hashmi/mlx-moe), [moe-stream](https://github.com/GOBA-AI-Labs/moe-stream), [Slipstream](https://github.com/Schero94/slipstream), [expert-sniper](https://github.com/walter-grace/expert-sniper)
- The [DeepInfer-Mac](https://arxiv.org/pdf/2610.36564) paper runs a 748B DeepSeek on a 24 GB MacBook Air.

It works, and it is slow: the reported speeds on 24 GB are around 0.5 to 2 tokens per second for 80B and up, because an SSD is far slower than RAM. Good for one hard question you can wait on. Too slow for chat or for an agent, which needs thousands of tokens per task. It also reads the SSD hard for hours.

## 9. Agents

An agent is a loop: the model sees the task and the results so far, asks for one tool, gets the output, and goes again until it decides it is done. The dashboard's agent has six tools: `list_dir`, `read_file`, `write_file`, `search`, `run` and `web_fetch`.

Local models are good at short loops with clear checks (write, run, read the error, fix). They are weaker at long plans, at large codebases and at knowing when they are wrong. Practical rules:

- Give it a task with a test it can run.
- Keep approval on until you trust a model on a kind of task.
- Read the diff. Always.

For a code-focused agent that maps a whole repository, [Aider](https://github.com/Aider-AI/aider) works with any of these servers:

```bash
OPENAI_API_BASE=http://127.0.0.1:8801/v1 OPENAI_API_KEY=local \
  aider --model openai/qwen4 --no-auto-commits --analytics-disable
```

## 10. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Mac slows to a crawl | Weights plus context too close to total RAM. Use a smaller model or close apps. |
| Model stuck on loading | Read `~/local-ai/backend.log`. Usually a missing file: rerun `get-models.sh` for that model. |
| `couldn't bind ... port 8801` | Another backend is still running: `nonos-local stop`, then start again. |
| Tor shows not running | `brew services start tor`, wait ten seconds, press check exit. |
| HTTP 429 while downloading over Tor | Hugging Face rate-limits Tor exits. Retry later, or download without `--tor`. |
| Agent says a path is protected | It tried to leave the workspace or touch a private folder. That is the sandbox doing its job. |
