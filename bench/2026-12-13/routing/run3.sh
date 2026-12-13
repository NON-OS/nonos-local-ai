#!/bin/zsh
setopt NO_BG_NICE
R=${0:A:h}
: > $R/engine.out
n=0
for d in 0 0.25 0 0.25 0 0.25 0 0.25; do
  n=$((n+1))
  while pgrep -q llama-server; do sleep 3; done
  GGML_METAL_NO_RESIDENCY=1 LLAMA_MOE_ROUTE_BIAS=$d BIN=$HOME/local-ai/src/llama.cpp/build-perreq/bin/llama-server ~/local-ai/venv/bin/python -I $R/engine_speed.py $d $n >> $R/engine.out 2>&1
done
echo ALLDONE >> $R/engine.out
