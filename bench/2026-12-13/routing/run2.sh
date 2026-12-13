#!/bin/zsh
setopt NO_BG_NICE
R=${0:A:h}
B=~/local-ai/src/llama.cpp-master/build-split/bin
: > $R/speed2.out
for d in 0 0.25 0.5 0 0.5 0.25 0; do
  while pgrep -q llama-server; do sleep 3; done
  LLAMA_MOE_CACHE_STATS_EVERY=4800 LLAMA_MOE_ROUTE_BIAS=$d BIN=$B/llama-server ~/local-ai/venv/bin/python -I $R/speed.py $d $RANDOM >> $R/speed2.out 2>&1
done
echo ALLDONE >> $R/speed2.out
