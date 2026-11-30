#!/usr/bin/env bash
# Cold start of an APK on a booted emulator: install, launch, wait, and fail if the
# app process died or logged a fatal exception. Usage: coldstart.sh APK OUT_DIR
set -uo pipefail
APK=$1; OUT=$2; PKG=app.pipestory.companion
mkdir -p "$OUT"
adb wait-for-device
echo "device: API $(adb shell getprop ro.build.version.sdk) abi $(adb shell getprop ro.product.cpu.abi) page $(adb shell getconf PAGE_SIZE)"
adb uninstall "$PKG" >/dev/null 2>&1 || true
adb install "$APK" || { echo "COLDSTART FAILED: install"; exit 1; }
adb logcat -c
adb shell am start -W -n "$PKG/.MainActivity"
sleep 20
adb exec-out screencap -p > "$OUT/coldstart.png" || true
adb logcat -d -v threadtime > "$OUT/logcat.txt"
grep -nE "FATAL EXCEPTION|AndroidRuntime|UnsatisfiedLinkError|DEBUG   :|Fatal signal|has died|tombstone" "$OUT/logcat.txt" | head -60 > "$OUT/crash-lines.txt" || true
cat "$OUT/crash-lines.txt"
PID=$(adb shell pidof "$PKG" | tr -d '\r')
if [ -z "$PID" ] || grep -qE "FATAL EXCEPTION|Fatal signal" "$OUT/crash-lines.txt"; then
  echo "COLDSTART FAILED: the app is not running after 20 s (pid '${PID}')"
  grep -nE "$PKG|AndroidRuntime|tauri|Tauri|wry|RustWebView" "$OUT/logcat.txt" | tail -80
  exit 1
fi
echo "COLDSTART OK: pid $PID"
