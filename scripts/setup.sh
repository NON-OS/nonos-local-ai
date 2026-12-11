#!/bin/bash
# First-run setup: look at this Mac, offer the models that fit, download them
# after you say yes, check them and add them to server/models.json.
#
#   scripts/setup.sh                 detect, show the plan, ask, download
#   scripts/setup.sh --dry-run       show everything, download and write nothing
#   scripts/setup.sh --yes           do not ask
#   scripts/setup.sh --tor           download through Tor (127.0.0.1:9050)
#   scripts/setup.sh --only <id>     just this model (repeat, or a,b)
#
# The model list lives in server/catalog.json. Downloads go through
# scripts/get-models.sh, the same path as a manual download.
set -euo pipefail

HOME_DIR="${NONOS_LOCAL_HOME:-$HOME/local-ai}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

say() { printf '\033[38;5;51m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[38;5;214m!!\033[0m %s\n' "$*"; }
die() { printf '\033[38;5;197mxx\033[0m %s\n' "$*"; exit 1; }

dry=0 yes=0 tor=0 only=()
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1 ;;
    --yes|-y) yes=1 ;;
    --tor) tor=1 ;;
    --only) [ $# -ge 2 ] || die "--only needs a model id"; only+=("$2"); shift ;;
    --only=*) only+=("${1#--only=}") ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
  shift
done

# --- install checks ----------------------------------------------------------
PY="$HOME_DIR/venv/bin/python"
missing=()
[ "$(uname -s)" = Darwin ] || missing+=("macOS")
command -v brew >/dev/null || missing+=("Homebrew (https://brew.sh)")
command -v llama-server >/dev/null || missing+=("llama.cpp")
command -v tor >/dev/null || missing+=("tor")
[ -x "$PY" ] || missing+=("Python environment in $HOME_DIR/venv")
[ -x "$HOME_DIR/venv/bin/hf" ] || missing+=("hf CLI in $HOME_DIR/venv")
if [ ${#missing[@]} -gt 0 ]; then
  warn "not installed yet: ${missing[*]}"
  [ $dry = 1 ] || die "run scripts/install.sh first, then this again"
  PY=python3
fi
PLAN=("$PY" -I "$REPO/server/setup_plan.py")

# --- machine and plan --------------------------------------------------------
say "This Mac"
"${PLAN[@]}" detect | sed 's/^/    /'
echo
say "Plan"
plan_out="$("${PLAN[@]}" plan)"
printf '%s\n' "$plan_out" | LC_ALL=C awk 'f || /^(A model can use|cannot set up)/ {f=1; print "    " $0}'
echo

if [ ${#only[@]} -gt 0 ]; then
  ids=$("${PLAN[@]}" ids --only "$(IFS=,; echo "${only[*]}")") || exit 1
  default=""
else
  ids=$("${PLAN[@]}" ids)
  default=$(printf '%s\n' "$ids" | head -1)
fi
[ -n "$ids" ] || die "nothing to set up on this machine (see the plan above)"
id_list=($ids)

# how much is left to download
need=$("${PLAN[@]}" files "${id_list[@]}" | while IFS=$'\t' read -r _ _ dir name bytes _; do
  f="$HOME_DIR/$dir/$name"
  if [ -f "$f" ] && [ "$(stat -f %z "$f")" = "$bytes" ]; then echo 0; else echo "$bytes"; fi
done | LC_ALL=C awk '{s+=$1} END {printf "%.1f", s/1e9}')
n=${#id_list[@]}; models="models"; [ "$n" = 1 ] && models="model"

if [ "$need" = "0.0" ]; then
  say "All $n $models already downloaded: ${id_list[*]}"
else
  printf 'Download these %s %s, %s GB? [y/N] ' "$n" "$models" "$need"
  if [ $dry = 1 ]; then echo "(dry run: not asking)"
  elif [ $yes = 1 ]; then echo "yes (--yes)"
  else
    read -r answer
    case "$answer" in y|Y|yes|YES|Yes) ;; *) echo "Nothing downloaded."; exit 0 ;; esac
  fi
fi

# --- download ----------------------------------------------------------------
gm=("$REPO/scripts/get-models.sh")
[ $tor = 1 ] && gm+=(--tor)
[ $dry = 1 ] && gm+=(--dry-run)
say "Download"
"${gm[@]}" "${id_list[@]}" | sed 's/^/    /'

# --- verify and register -----------------------------------------------------
if [ $dry = 1 ]; then
  say "Would verify sizes and sha256 of: ${id_list[*]}"
else
  say "Verify"
  "${PLAN[@]}" verify "${id_list[@]}" | sed 's/^/    /' || die "a file did not check out; delete it and run this again"
fi

say "Register in server/models.json"
reg=("${PLAN[@]}" register)
[ $dry = 1 ] && reg+=(--dry-run)
[ -n "$default" ] && reg+=(--default "$default")
"${reg[@]}" "${id_list[@]}" | sed 's/^/    /'

if [ $dry = 1 ]; then say "Dry run done. Nothing was downloaded or written."
else say "Done. Start it with: nonos-local"; fi
