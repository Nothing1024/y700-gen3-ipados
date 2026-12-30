#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Safe pure-RAM (`fastboot boot`) launcher for TB321FU iPadOS 27.0.1 (24A446) [Experimental Stage WIP].
#
# Non-negotiable safety guards:
#   1. NEVER executes `fastboot flash` or `fastboot erase` (persistent boot_<slot> flashing is intentionally
#      unsupported in this experimental stage — rebooting always returns cleanly to Android 16).
#   2. Requires an explicit `--serial <DEVICE_SERIAL>`.
#   3. Blocks `*_initdata.img` (`data-reset=1`) by default so users never accidentally wipe an initialized
#      APFS Data volume; pass `--allow-one-time-initdata` (or `--init-data-confirm`) ONLY for the single
#      first-time Data initialization.
#   4. Verifies Android Boot Image v4 (`ANDROID!`) magic, runs `tb321fu_ipados27_gate2.py --image` sidecar
#      verification for Gate-2 `*_live.img` images (rejecting missing or tampered `*_report.json` BEFORE any
#      `fastboot` device query), and checks bootloader preconditions before `fastboot -s <SERIAL> boot <IMAGE>`.

set -euo pipefail

SERIAL=""
IMAGE=""
ALLOW_INITDATA=0
ALLOW_DEV=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage:
  bash scripts/boot-tb321fu-ipados27.sh --serial <DEVICE_SERIAL> --image <path/to/tb321fu_ipados27_*_live.img> [--dry-run]

One-time APFS Data initialization ONLY (wipes existing iPadOS Data volume!):
  bash scripts/boot-tb321fu-ipados27.sh --serial <DEVICE_SERIAL> --image <path/to/tb321fu_ipados27_*_initdata.img> --allow-one-time-initdata
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --serial|-s)
      SERIAL="${2:-}"
      shift 2
      ;;
    --image|-i)
      IMAGE="${2:-}"
      shift 2
      ;;
    --allow-one-time-initdata|--init-data-confirm)
      ALLOW_INITDATA=1
      shift
      ;;
    --allow-dev)
      ALLOW_DEV=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "[FATAL] Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$SERIAL" || -z "$IMAGE" ]]; then
  echo "[FATAL] Both --serial <DEVICE_SERIAL> and --image <IMAGE_PATH> are required." >&2
  usage >&2
  exit 2
fi

if [[ ! -f "$IMAGE" ]]; then
  echo "[FATAL] Boot image does not exist: $IMAGE" >&2
  exit 1
fi

BASENAME="$(basename "$IMAGE")"
BASE_LOW="$(printf '%s' "$BASENAME" | tr '[:upper:]' '[:lower:]')"
if [[ "$BASE_LOW" == *"initdata"* && "$ALLOW_INITDATA" -ne 1 ]]; then
  echo "[FATAL] Blocked *_initdata.img ($BASENAME): booting initdata wipes the persistent APFS Data volume!" >&2
  echo "        For normal boots, pass the *_live.img file instead." >&2
  echo "        For the ONE-TIME initial Data format only, add --allow-one-time-initdata." >&2
  exit 3
fi

if [[ ( "$BASE_LOW" == *"diagd"* || "$BASE_LOW" == *"_dev_"* ) && "$ALLOW_DEV" -ne 1 ]]; then
  echo "[FATAL] Refusing to boot dev/diagd image ($BASENAME) without --allow-dev." >&2
  exit 4
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

env -u SDKROOT python3 - "$IMAGE" "$ALLOW_INITDATA" "$SCRIPT_DIR" <<'PY'
import hashlib, json, pathlib, sys

img = pathlib.Path(sys.argv[1]).resolve()
allow_init = sys.argv[2] == "1"
script_dir = pathlib.Path(sys.argv[3]).resolve()
raw = img.read_bytes()
if len(raw) < 8 or raw[:8] != b"ANDROID!":
    raise SystemExit(f"[FATAL] {img.name} does not start with ANDROID! boot header magic.")

if b"data-reset=1" in raw and not allow_init:
    raise SystemExit(f"[FATAL] {img.name} contains 'data-reset=1' inside its payload; refusing without --allow-one-time-initdata.")

low = img.name.lower()
if low.startswith("tb321fu_ipados27_") and low.endswith("_live.img") and not low.startswith("tb321fu_ipados27_gate1"):
    rep_path = img.with_name(img.name[: -len("_live.img")] + "_report.json")
    if not rep_path.is_file():
        raise SystemExit(f"[FATAL] Missing companion report JSON for live image: {rep_path}")
    rep = json.loads(rep_path.read_text(encoding="utf-8"))
    live_meta = rep.get("variants", {}).get("live", {})
    if "kernel_args" in live_meta:
        sys.path.insert(0, str(script_dir))
        import tb321fu_ipados27_gate2 as gate  # type: ignore
        gate.verify_live_image(img)
    else:
        exp_sha = live_meta.get("image_sha256")
        got_sha = hashlib.sha256(raw).hexdigest()
        if not exp_sha or exp_sha != got_sha:
            raise SystemExit(f"[FATAL] Image SHA-256 ({got_sha}) != {rep_path.name} ({exp_sha})")
print(f"[OK] Verified pure-RAM boot image: {img.name} ({len(raw) / (1024*1024):.2f} MiB)")
PY

echo "[NOTICE] Experimental Stage WIP — NOT daily-driver ready. Pure-RAM boot ONLY (zero flash, zero partition modification)."

if command -v fastboot >/dev/null 2>&1; then
  FB_LIST="$(fastboot -s "$SERIAL" devices 2>/dev/null | awk 'NF >= 2 {print $1}')"
else
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[DRY-RUN] Would run: fastboot -s $SERIAL boot $IMAGE"
    exit 0
  fi
  echo "[FATAL] fastboot not found in PATH." >&2
  exit 1
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[DRY-RUN] Would run: fastboot -s $SERIAL boot $IMAGE"
  exit 0
fi

if ! printf '%s\n' "$FB_LIST" | grep -Fqx -- "$SERIAL"; then
  echo "[FATAL] Requested fastboot serial '$SERIAL' not found." >&2
  exit 6
fi

IS_USER="$(fastboot -s "$SERIAL" getvar is-userspace 2>&1 | awk -F':' '/is-userspace:/ {gsub(/[[:space:]]/, "", $2); print $2}')"
UNLOCKED="$(fastboot -s "$SERIAL" getvar unlocked 2>&1 | awk -F':' '/unlocked:/ {gsub(/[[:space:]]/, "", $2); print $2}')"
if [[ "$IS_USER" != "no" ]]; then
  echo "[FATAL] Device is in userspace fastbootd (is-userspace=$IS_USER); reboot to Bootloader Fastboot first." >&2
  exit 8
fi
if [[ "$UNLOCKED" != "yes" ]]; then
  echo "[FATAL] Bootloader is locked (unlocked=$UNLOCKED)." >&2
  exit 9
fi

exec fastboot -s "$SERIAL" boot "$IMAGE"
