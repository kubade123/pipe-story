#!/usr/bin/env bash
# CI (android-emulator job), after the emulator has booted: the PC side
# (pipestory-sync on 127.0.0.1, reached from the emulator as 10.0.2.2) and the
# end-to-end test. Usage: run-emulator-test.sh APK SYNC_BIN OUT_DIR
set -euo pipefail
APK=$1; SYNC=$2; OUT=$3
HOME_PC=${RUNNER_TEMP:-/tmp}/pipestory-pc
rm -rf "$HOME_PC"; mkdir -p "$HOME_PC" "$OUT"
export PIPESTORY_HOME=$HOME_PC PIPESTORY_PC_NAME="CI PC"
# the story day: yesterday in the simulated zone (+07:00), so every phone session is in the past
DAY=$(date -u -d '+7 hours -1 day' +%F)
chmod +x "$SYNC"
"$SYNC" serve --home "$HOME_PC" --bind 127.0.0.1 --port 47823 --advertise 10.0.2.2 \
  --pair-file "$HOME_PC/pair.txt" --qr-svg "$OUT/pc-pairing-qr.svg" > "$OUT/pipestory-sync.out" 2>&1 &
SYNC_PID=$!
trap 'kill $SYNC_PID 2>/dev/null || true; cp "$HOME_PC/logs/sync.log" "$OUT/" 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do [ -s "$HOME_PC/pair.txt" ] && break; sleep 0.2; done
cat "$OUT/pipestory-sync.out"
adb wait-for-device
# test hooks of the release APK (WebView DevTools, simulated phone day): adb-only property
adb shell setprop debug.pipestory.test 1
python tools/android-e2e/android_test.py --apk "$APK" --sync-bin "$SYNC" --home "$HOME_PC" \
  --pair-file "$HOME_PC/pair.txt" --date "$DAY" --out "$OUT"
