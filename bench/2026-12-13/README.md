# 13 December 2026: the 180B against llama.cpp master, heat, and drafting

One 24 GB Apple M5 (MacBook Air, fanless), macOS 26.6, on the charger. Model: Qwen3.8 Flash-Next
GSQ-RCO IQ2_XS, 68.5 GB. Every run: `--cpu-moe --lazy-mode on --jinja -c 8192 -np 1 -ub 8 --moe-cache-mib 10240`,
the model's MTP head as drafter, temperature 0, seed 7. Each `.log` is the server's own log.

| Files | What |
|---|---|
| `cool-master-1/2`, `cool-nonos-1/2` | llama.cpp master 196ccf48f against the NØNOS engine, run in turn, each after the Mac cooled to thermal level 0: the same 300-word answer three times, then a 1000-token answer with watts |
| `mac24`, `mac16` | the engine with the 24 GB cache (10 GB) and a 16 GB-class cache (4 GB): prompt reading at 128, 512 and 2048 tokens, a 1000-token answer, and for mac24 ten minutes of nonstop writing |
| `cool24` | the engine on a cool Mac: the 300-word answer three times and a 1000-token answer |
| `drafting-ab` | draft length and confidence cutoff set per request on one server, five settings for prose and five for a code edit, three rounds in turn; every answer hashed |
| `bench180.py`, `ab.py`, `sweep.py` | the scripts that made them; `scripts/bench_engine.py` is the cleaned-up version for any Mac |

Watts are the whole Mac's, from the battery controller (no sudo). The 16 GB-class run keeps this Mac's 24 GB
of RAM for everything but the cache, so a real 16 GB Mac would be slower.

## routing/: cache-aware routing

| Files | What |
|---|---|
| `q-*.log` | llama-perplexity with `--kl-divergence` on 4,096 tokens of this repo's docs: δ 0 is the base, then 0.1, 0.25, 0.5, 1 |
| `speed2.out` | llama.cpp master with the split-phase port and routing: δ 0, 0.25 and 0.5 in turn, tok/s and cache hit rate |
| `engine.out`, `engine-*.log` | the NØNOS engine, δ 0 and 0.25 in turn, eight sessions, the dashboard's flags |
| `*.py`, `*.sh` | the scripts that ran them |

## prompt/: big prompt chunks read straight from the SSD

`ub.out` has one row per chunk size (`-ub`): time to the first token and prompt tok/s at 515 and 2052 tokens, then a
300-word answer's tok/s. Chunks of 8 and 64 are the engine before the change (64 was stopped after half the prompt, at
3.9 tok/s, see `ub64.log`); 512, 1024 and 2048 are with the parallel direct reads. All on a hot Mac.

## record/: llama.cpp master against the engine at full power

`rec-master-1/2` and `rec-nonos-1/2`, run in turn, each after the Mac cooled to thermal level 0, on battery
(full power; the charger had given only 17 W in the morning). Same flags for both, `-ub 8`. `rec.out` ends with
the current engine's one-command benchmark (`scripts/bench_engine.py`), with the 1024-token prompt chunks.
