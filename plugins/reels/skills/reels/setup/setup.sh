#!/bin/sh
# Reels setup, step one (Mac and Linux). Windows uses setup.ps1, which does the same thing.
# Fetches uv (a small Python manager) into the Reels folder, uses it to fetch Python 3.12,
# then hands over to setup.py. No Homebrew, no admin password, nothing installed system-wide.
# Run: sh setup/setup.sh [--check]
set -e
SKILL_DIR=$(cd "$(dirname "$0")/.." && pwd)

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    # Git Bash on Windows: hand over to the PowerShell version
    exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$SKILL_DIR/setup/setup.ps1")" "$@" ;;
esac

RH="${REELS_HOME:-$HOME/Reels}"
case "$RH" in "~"*) RH="$HOME${RH#"~"}" ;; esac
TOOLS="$RH/.tools"
UV="$TOOLS/uv/uv"
UV_VERSION=0.12.8

if [ ! -x "$UV" ]; then
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64)  T=aarch64-apple-darwin;      SUM=8ce083658dbff20143607ca7af8e0c1d64b6fd7bf03a5cdcb62bf3d47d991b5f ;;
    Darwin-x86_64) T=x86_64-apple-darwin;       SUM=bfcd4407de99e0a2c1904df0902fa1795653d4edd145358e6561527e746a4f16 ;;
    Linux-x86_64)  T=x86_64-unknown-linux-gnu;  SUM=2e2b37e9811e17675a9e70bed5e1a58fc8c0388be63d751d72cc735188c149ff ;;
    Linux-aarch64|Linux-arm64) T=aarch64-unknown-linux-gnu; SUM=ba8661f4fd207c8e94814191598e619b355ac10d5014e851e21eb800f9ef2b00 ;;
    *) echo "FAIL  Reels setup does not support $(uname -s) $(uname -m)."; exit 1 ;;
  esac
  echo "Fetching uv $UV_VERSION (the Python installer, about 20 MB, once) ..."
  mkdir -p "$TOOLS/uv"
  TMP=$(mktemp -d)
  curl -fsSL --retry 3 "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$T.tar.gz" -o "$TMP/uv.tar.gz"
  GOT=$( (shasum -a 256 "$TMP/uv.tar.gz" 2>/dev/null || sha256sum "$TMP/uv.tar.gz") | awk '{print $1}')
  if [ "$GOT" != "$SUM" ]; then
    echo "FAIL  The uv download did not match its checksum. Check the internet connection and run setup again."
    rm -rf "$TMP"; exit 1
  fi
  tar -xzf "$TMP/uv.tar.gz" -C "$TMP"
  mv "$TMP/uv-$T/uv" "$UV"
  chmod +x "$UV"
  rm -rf "$TMP"
fi

export UV_PYTHON_INSTALL_DIR="$TOOLS/python"
export UV_PYTHON_PREFERENCE=only-managed
"$UV" python install 3.12 --quiet
PY=$("$UV" python find 3.12)
exec "$PY" "$SKILL_DIR/setup/setup.py" "$@"
