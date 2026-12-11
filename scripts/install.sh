#!/bin/bash
# Install the runtimes NØNOS LOCAL needs, each from a source you can check.
#
#   - Python 3.12 and llama.cpp from Homebrew
#   - LookAtMyQuant runtime pinned to an audited commit (see docs/SAFETY.md)
#   - Tor from Homebrew, as a local service on 127.0.0.1:9050
#
# Models are a separate step: scripts/get-models.sh
set -euo pipefail

HOME_DIR="${NONOS_LOCAL_HOME:-$HOME/local-ai}"
LAMQ_COMMIT="42cd33945fe88e9908b16f2dfe5f41d025f16cb0"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

say() { printf '\033[38;5;51m==>\033[0m %s\n' "$*"; }
die() { printf '\033[38;5;197mxx\033[0m %s\n' "$*"; exit 1; }

[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || die "Apple Silicon Mac only"
command -v brew >/dev/null || die "Homebrew is required: https://brew.sh"

say "Homebrew packages: python@3.12 llama.cpp tor"
brew install python@3.12 llama.cpp tor

say "Python environment in $HOME_DIR/venv"
mkdir -p "$HOME_DIR/models" "$HOME_DIR/workspace"
"$(brew --prefix python@3.12)/bin/python3.12" -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/pip" install -q --upgrade pip
"$HOME_DIR/venv/bin/pip" install -q \
  "git+https://github.com/ShinMegamiBoson/lookatmyquant.git@$LAMQ_COMMIT" \
  "huggingface_hub" "httpx[socks]"

say "Tor as a local service"
brew services start tor >/dev/null
sleep 3
nc -z 127.0.0.1 9050 && say "Tor listening on 127.0.0.1:9050" || say "Tor not up yet; check: brew services list"

say "Command on your PATH"
mkdir -p "$HOME/.local/bin"
ln -sf "$REPO/bin/nonos-local" "$HOME/.local/bin/nonos-local"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *)
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
  say "added ~/.local/bin to PATH in ~/.zshrc (open a new terminal)";;
esac

say "Safety tests"
(cd "$REPO" && python3 -m unittest discover -s tests) || die "safety tests failed; do not run the agent"

say "Done. Next: scripts/get-models.sh, then: nonos-local"
