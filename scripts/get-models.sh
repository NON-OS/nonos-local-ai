#!/bin/bash
# Download models, weights in safe formats only (.safetensors, .gguf,
# plus raw tables the runtime memory-maps). Nothing that can run code.
# Repos, file names and sizes come from server/catalog.json.
#
#   scripts/get-models.sh             qwen4u and deepseek (about 31 GB)
#   scripts/get-models.sh qwen4u      any catalog id: python3 server/setup_plan.py plan
#   scripts/get-models.sh --tor ...   download through Tor (Hugging Face
#                                     often rate-limits Tor exits: HTTP 429)
#   scripts/get-models.sh --dry-run   show what would be downloaded, download nothing
#
# scripts/setup.sh picks the models that fit this Mac and calls this script.
set -euo pipefail

HOME_DIR="${NONOS_LOCAL_HOME:-$HOME/local-ai}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
HF="$HOME_DIR/venv/bin/hf"
PY="$HOME_DIR/venv/bin/python"
[ -x "$PY" ] || PY=python3
PLAN=("$PY" -I "$REPO/server/setup_plan.py")

tor=0 dry=0 targets=()
for a in "$@"; do
  case "$a" in
    --tor) tor=1 ;;
    --dry-run) dry=1 ;;
    -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) targets+=("$a") ;;
  esac
done
[ ${#targets[@]} -eq 0 ] && targets=(qwen4u deepseek)
# Tor only (set in the dashboard): never download directly
[ -e "${NONOS_LOCAL_HOME:-$HOME/local-ai}/tor-only" ] || [ "${NONOS_LOCAL_TOR_ONLY:-}" = 1 ] && tor=1
[ $dry = 1 ] || [ -x "$HF" ] || { echo "run scripts/install.sh first"; exit 1; }

if [ $tor = 1 ]; then
  if [ $dry = 1 ]; then echo "would download through Tor (socks5h://127.0.0.1:9050)"
  else
    nc -z 127.0.0.1 9050 || { echo "Tor is not running: brew services start tor"; exit 1; }
    export HTTPS_PROXY=socks5h://127.0.0.1:9050 HTTP_PROXY=socks5h://127.0.0.1:9050
    echo "downloading through Tor"
  fi
fi

# one line per file: id repo dir name bytes sha256
lines="$("${PLAN[@]}" files "${targets[@]}")" || exit 1

last=""
while IFS=$'\t' read -r id repo dir name bytes sha; do
  dest="$HOME_DIR/$dir"
  if [ "$id" != "$last" ]; then echo "== $id  ($repo)"; last="$id"; fi
  gb=$(LC_ALL=C awk -v b="$bytes" 'BEGIN{printf "%.1f", b/1e9}')
  if [ -f "$dest/$name" ] && [ "$(stat -f %z "$dest/$name" 2>/dev/null || stat -c %s "$dest/$name")" = "$bytes" ]; then
    echo "   have $name ($gb GB)"; continue
  fi
  if [ $dry = 1 ]; then
    echo "   would run: hf download $repo --include $name --local-dir $dest   ($gb GB)"; continue
  fi
  "$HF" download "$repo" --include "$name" --local-dir "$dest" || {
    [ -n "${HTTPS_PROXY:-}" ] && echo "Hugging Face refused the Tor exit. Retry later, or run without --tor."
    exit 1; }
done <<< "$lines"

[ $dry = 1 ] && exit 0

# Refuse to keep any file type that could carry code.
M="$HOME_DIR/models"
find "$M" -type f \( -name "*.pkl" -o -name "*.pickle" -o -name "*.pt" -o -name "*.pth" -o -name "*.py" \) \
  -not -path "*/.cache/*" -print -delete | sed 's/^/removed, could carry code: /' || true
echo "done: $(du -sh "$M" | cut -f1) in $M"
