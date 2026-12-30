#!/usr/bin/env bash
set -euo pipefail
board="$(cd "$(dirname "$0")/.." && pwd)"
geni="$board/../refs/UniXNU-sheng/package"
work="$(mktemp -d)"
trap 'rm -f "$work/check"; rmdir "$work"' EXIT
clang -std=c11 -O1 -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I"$board/package" -I"$geni" "$board/tests/test-backlight.c" "$geni/GeniI2c.c" -o "$work/check"
"$work/check"
