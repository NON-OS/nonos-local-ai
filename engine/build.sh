#!/bin/zsh
# Builds the NØNOS engine: llama.cpp with fast expert reads for models bigger than your RAM.
#
# Mixture-of-experts models keep most of their weights on the SSD. When the experts a token
# needs are not in memory, stock llama.cpp copies them out of the memory-mapped file, one page
# fault at a time (about 0.2 GB/s on an M5). This patch reads them with parallel direct reads
# straight into the GPU's shared memory instead (about 7 GB/s from the same SSD).
#
# Measured on a MacBook Air M5, 24 GB, Qwen3.8-Flash-Next (125B MoE + 51B n-gram table):
#   stock     3.6 to 5.1 tok/s writing,  2.5 tok/s reading the prompt
#   patched  10.8 to 11.7 tok/s writing, 15.6 to 20.3 tok/s reading the prompt
#   + 10 GB cache, MTP draft, no residency sets: 16.1 to 16.7 tok/s
#
# Usage: engine/build.sh [--tor]  builds into ~/local-ai/engine/bin/llama-server
# Needs: Xcode Command Line Tools, cmake and ninja (brew install cmake ninja)
set -euo pipefail

COMMIT=1579b0254                      # llama.cpp 1.1.1, the version the patch is written for
HERE=${0:A:h}
HOME_DIR=${NONOS_LOCAL_HOME:-$HOME/local-ai}
SRC=$HOME_DIR/src/llama.cpp
OUT=$HOME_DIR/engine/bin

# Tor only (set in the dashboard) or --tor: fetch llama.cpp through Tor, never directly
git_net=()
if [[ ${1:-} == --tor || -e $HOME_DIR/tor-only || ${NONOS_LOCAL_TOR_ONLY:-} == 1 ]]; then
  nc -z 127.0.0.1 9050 || { echo "Tor only is on but Tor is not running: brew services start tor"; exit 1; }
  git_net=(-c http.proxy=socks5h://127.0.0.1:9050 -c https.proxy=socks5h://127.0.0.1:9050)
  # anything else in the build that reaches the network (cmake downloads) goes through Tor as well
  export ALL_PROXY=socks5h://127.0.0.1:9050 HTTPS_PROXY=socks5h://127.0.0.1:9050 https_proxy=socks5h://127.0.0.1:9050
  echo "fetching through Tor"
fi

for tool in git cmake ninja; do
  command -v $tool >/dev/null || { echo "missing $tool: brew install cmake ninja"; exit 1; }
done
[[ $(uname -m) == arm64 ]] || { echo "Apple Silicon only"; exit 1; }

if [[ ! -d $SRC/.git ]]; then
  mkdir -p ${SRC:h}
  git "${git_net[@]}" clone --filter=blob:none https://github.com/ggml-org/llama.cpp.git $SRC
fi
cd $SRC
git "${git_net[@]}" fetch -q origin $COMMIT 2>/dev/null || true
git checkout -q --force $COMMIT
git apply --check $HERE/moe-fast-read.patch
git apply $HERE/moe-fast-read.patch

# The newest SDK that ships with the Command Line Tools can be ahead of the OS and fail to link.
# Use the SDK that matches this macOS when there is one.
os=$(sw_vers -productVersion | cut -d. -f1,2)
sdk=$(ls -d /Library/Developer/CommandLineTools/SDKs/MacOSX[0-9]*.[0-9]*.sdk 2>/dev/null |
  sed -E 's/.*MacOSX([0-9]+)\.([0-9]+)\.sdk/\1 \2 &/' |
  awk -v os=$os 'BEGIN { split(os, v, ".") } $1 < v[1] || ($1 == v[1] && $2 <= v[2])' |
  sort -k1,1n -k2,2n | tail -1 | cut -d' ' -f3)
[[ -n $sdk ]] || sdk=$(xcrun --show-sdk-path)
export SDKROOT=$sdk

# the engine runs with --no-webui: never download llama.cpp's prebuilt chat UI at build time
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_SYSROOT=$sdk \
  -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF \
  -DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_UI=OFF
cmake --build build --target llama-server -j $(sysctl -n hw.perflevel0.physicalcpu)

mkdir -p $OUT
cp build/bin/llama-server $OUT/llama-server
git checkout -q --force $COMMIT      # leave the clone clean; the patch lives in this repo
echo "built $OUT/llama-server"
