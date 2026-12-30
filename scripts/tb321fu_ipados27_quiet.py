# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Fail closed before an unattended timed live test. All checks are read-only."""
import re
import subprocess

# Query the stream levels without playing or adjusting them. The alarm stream
# has a minimum setting of one on this device, so require actual mute as well.
CHECK = """getprop ro.product.model
getprop ro.boot.slot_suffix
getprop sys.boot_completed
settings get global zen_mode
settings get secure charging_sounds_enabled
settings get secure charging_vibration_enabled
settings get system haptic_feedback_enabled
dumpsys audio | grep -A 5 '^- STREAM_ALARM:'
for s in 1 2 3 4 5; do cmd media_session volume --stream $s --get | grep 'volume is'; done
dumpsys battery | grep -E '^  (level|temperature):'
dumpsys power | grep -E 'mWakefulness=|mWakefulnessChanging=|mIsPowered='
"""


class IdleTransition(ValueError):
    """All other evidence passed and Android explicitly reports a pending idle transition."""


def validate(raw, slot):
    if slot not in ("_a", "_b") or raw.splitlines()[:7] != ["TB321FU", slot, "1", "2", "0", "0", "0"]:
        raise ValueError("Target, Android boot, quiet mode or haptics changed")
    if (raw.count("- STREAM_ALARM:") != 1 or len(re.findall(r"^[ \t]*Muted:", raw, re.M)) != 1
            or not re.search(r"^- STREAM_ALARM:\s*\n\s*Muted: true\s*$", raw, re.M)):
        raise ValueError("Alarm mute not confirmed")
    if raw.count("volume is") != 5 or re.findall(r"volume is (\d+) ", raw) != ["0"] * 5:
        raise ValueError("All five volume streams must be silent")

    def field(label, pattern):
        # Do not ignore a malformed, possibly conflicting, duplicate line.
        values = re.findall(pattern, raw, re.M)
        if raw.count(label) != len(values) or len(set(values)) != 1:
            raise ValueError("Missing or conflicting Android power values")
        return values[0]

    if field("mIsPowered=", r"^\s*mIsPowered=(\w+)$") != "true":
        raise ValueError("External power not confirmed")
    level = int(field("  level:", r"^  level: (\d+)$"))
    temp = int(field("  temperature:", r"^  temperature: (-?\d+)$"))
    # Conservative preflight margin for this test, not a device limit.
    if not 50 <= level <= 100 or not 100 <= temp < 390:
        raise ValueError("Outside unattended battery preflight range")
    # Only a display transition is retryable on return. Check every other
    # field first so a later reading cannot hide an earlier failure.
    wake = field("mWakefulness=", r"^\s*mWakefulness=(\w+)$")
    changing = field("mWakefulnessChanging=", r"^\s*mWakefulnessChanging=(\w+)$")
    if wake not in {"Dozing", "Asleep"} or changing != "false":
        pending = wake in {"Dozing", "Asleep"} and changing == "true"
        error = (IdleTransition if pending else ValueError)("Android not idle")
        # Keep the exact exception and message. Only closed categories may be logged.
        error.idle_wake = wake if wake in {"Dozing", "Asleep", "Awake", "Dreaming"} else "other"
        error.idle_changing = changing if changing in {"true", "false"} else "other"
        raise error
    return level, temp


def verify_idle(serial, slot):
    if not serial:
        raise ValueError("A serial is required")
    proc = subprocess.run(["adb", "-s", serial, "shell", CHECK], timeout=20,
                          check=True, capture_output=True, text=True)
    return validate(proc.stdout, slot)
