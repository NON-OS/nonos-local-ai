#!/bin/zsh
setopt NO_BG_NICE
cd ${0:A:h}
PY=~/local-ai/venv/bin/python
MASTER=~/local-ai/src/llama.cpp-master/build/bin/llama-server
cool() {
  for i in $(seq 1 240); do
    L=$(notifyutil -g com.apple.system.thermalpressurelevel | awk '{print $2}')
    [[ $L == 0 ]] && break
    sleep 15
  done
  sleep 90
}
: > rec.out
for r in 1 2; do
  cool; echo "$(date +%T) power: $(pmset -g batt | head -1)" >> rec.out; BIN=$MASTER $PY -I bench180.py rec-master-$r 10240 >> rec.out 2>&1
  cool; echo "$(date +%T) power: $(pmset -g batt | head -1)" >> rec.out; $PY -I bench180.py rec-nonos-$r 10240 >> rec.out 2>&1
done
cool; echo "$(date +%T) power: $(pmset -g batt | head -1)" >> rec.out
$PY -I ~/nonos-local-ai/scripts/bench_engine.py >> rec.out 2>&1
echo ALLDONE >> rec.out
