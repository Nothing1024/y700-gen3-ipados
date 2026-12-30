#!/usr/bin/env bash
set -euo pipefail
board="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -f "$work/check"; rmdir "$work"' EXIT
clang++ -std=c++17 -O1 -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I"$board/package" -I"$board/../refs/UniXNU/drivers/GopFramebuffer" "$board/tests/test-scanout.cpp" -o "$work/check"
"$work/check"
