#!/bin/zsh
# Cache-aware routing on master+split: quality (KL divergence against delta 0), then speed and hit rate.
setopt NO_BG_NICE
R=${0:A:h}
B=~/local-ai/src/llama.cpp-master/build-split/bin
M=~/local-ai/models/qwen38-flash-next-uncensored-iq2xs
GG=$M/IQ2_XS/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-IQ2_XS-00001-of-00002.gguf
PPL=($B/llama-perplexity -m $GG -f $R/text.txt -c 512 --chunks 8 -b 512 -ub 8 -cmoe --moe-cache-mib 10240)
while pgrep -q llama-server; do sleep 5; done
LLAMA_MOE_ROUTE_BIAS=0 $PPL --kl-divergence-base $R/base.kld > $R/q-0.log 2>&1
for d in 0.1 0.25 0.5 1.0; do
  LLAMA_MOE_ROUTE_BIAS=$d $PPL --kl-divergence-base $R/base.kld --kl-divergence > $R/q-$d.log 2>&1
done
echo QDONE > $R/q.done
for round in 1 2; do
  for d in 0 0.25 0 0.5; do
    LLAMA_MOE_ROUTE_BIAS=$d BIN=$B/llama-server EXTRA="" ~/local-ai/venv/bin/python -I $R/speed.py $d $round >> $R/speed.out 2>&1
  done
done
echo ALLDONE >> $R/speed.out
rm -f $R/base.kld
