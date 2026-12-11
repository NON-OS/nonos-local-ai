#!/bin/bash
# Download the models, weights in safe formats only (.safetensors, .gguf,
# plus raw tables the runtime memory-maps). Nothing that can run code.
#
#   scripts/get-models.sh             all three (about 41 GB)
#   scripts/get-models.sh qwen4       one of: qwen4 deepseek qwen27
#   scripts/get-models.sh --tor ...   download through Tor (Hugging Face
#                                     often rate-limits Tor exits: HTTP 429)
set -euo pipefail

HOME_DIR="${NONOS_LOCAL_HOME:-$HOME/local-ai}"
HF="$HOME_DIR/venv/bin/hf"
M="$HOME_DIR/models"
[ -x "$HF" ] || { echo "run scripts/install.sh first"; exit 1; }

if [ "${1:-}" = "--tor" ]; then
  shift
  nc -z 127.0.0.1 9050 || { echo "Tor is not running: brew services start tor"; exit 1; }
  export HTTPS_PROXY=socks5h://127.0.0.1:9050 HTTP_PROXY=socks5h://127.0.0.1:9050
  echo "downloading through Tor"
fi

get() {  # repo dest pattern...
  local repo="$1" dest="$2"; shift 2
  for pat in "$@"; do
    "$HF" download "$repo" --include "$pat" --local-dir "$dest" || {
      [ -n "${HTTPS_PROXY:-}" ] && echo "Hugging Face refused the Tor exit. Retry later, or run without --tor."
      exit 1; }
  done
}

targets=("$@"); [ ${#targets[@]} -eq 0 ] && targets=(qwen4 deepseek qwen27)

for t in "${targets[@]}"; do
  case "$t" in
    qwen4)
      echo "== Qwen4-35B-A3B LookAtMyQuant 14.7 GB (21.7 GB on disk)"
      get shinmegamiboson/Qwen4-35B-A3B-LookAtMyQuant-14.7GB "$M/qwen4-35b-lamq-14.7gb" \
        "*.safetensors" "*.json" "*.jinja" "*.txt" "ple_ngram.bin" "ple_ngram_index.bin" ;;
    deepseek)
      echo "== DeepSeek-V4-Pro distilled Qwen3.5 9B uncensored, Q6_K (7 GB)"
      get mradermacher/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic-GGUF "$M/deepseek-distill-9b-uncensored" \
        "DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic.Q6_K.gguf" ;;
    qwen27)
      echo "== Qwen3.8-27B abliterated, MLX MXFP4 (15 GB)"
      get Shiftedx/Qwen3.8-27B-Abliterated-MLX-MXFP4 "$M/qwen38-27b-abliterated-mlx" \
        "*.safetensors" "*.json" "*.jinja" "*.txt" ;;
    *) echo "unknown model $t (qwen4 deepseek qwen27)"; exit 1 ;;
  esac
done

# Refuse to keep any file type that could carry code.
bad=$(find "$M" -type f \( -name "*.pkl" -o -name "*.pickle" -o -name "*.pt" -o -name "*.pth" -o -name "*.py" \) -not -path "*/.cache/*" || true)
if [ -n "$bad" ]; then echo "removing files that could carry code:"; echo "$bad"; echo "$bad" | xargs rm -f; fi
echo "done: $(du -sh "$M" | cut -f1) in $M"
