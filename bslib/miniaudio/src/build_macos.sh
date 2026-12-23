#!/bin/sh
# Builds the music library for macOS (needs the Xcode command-line tools:
#   xcode-select --install).  Run from this folder; the result goes into ../
set -e
cd "$(dirname "$0")"
ARCH=$(uname -m); [ "$ARCH" = "arm64" ] || ARCH=x86_64
cc -O2 -shared -fPIC -fvisibility=hidden -o "../miniaudio-macos-$ARCH.dylib" miniaudio.c -lpthread -lm
echo "built ../miniaudio-macos-$ARCH.dylib"
