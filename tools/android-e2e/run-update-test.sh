#!/usr/bin/env bash
# CI (android update e2e job), after the emulator has booted: a local update feed on the
# host (reached from the emulator as 127.0.0.1 through adb reverse) and the test.
# Usage: run-update-test.sh OLD_APK NEW_APK OUT_DIR
set -euo pipefail
OLD=$1; NEW=$2; OUT=$3
PORT=8766
FEED=${RUNNER_TEMP:-/tmp}/update-feed
rm -rf "$FEED"; mkdir -p "$FEED/good" "$FEED/badhash" "$FEED/badsigner" "$OUT"
OUT=$(cd "$OUT" && pwd)  # absolute: the feed server below runs in another directory
# everything below also goes to the artifact (a failure in the feed setup leaves its trace)
exec > >(tee "$OUT/run-update-test.log") 2>&1
set -x
KEYTOOL=$(command -v keytool || echo "$JAVA_HOME/bin/keytool")
BT=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)
VERSION=$(python3 -c "import json; print(json.load(open('mobile/src-tauri/tauri.conf.json'))['version'])")
NOTES=docs/releases/v$VERSION-android-preview
if [ ! -f "$NOTES.en.md" ]; then  # notes are generated at release time: use sample ones
  mkdir -p "$FEED/notes"; NOTES=$FEED/notes/v$VERSION-android-preview
  printf '# v%s\n\n- **Sample headline.** Something changed.\n' "$VERSION" > "$NOTES.en.md"
  printf '# v%s\n\n- **Judul contoh.** Ada yang berubah.\n' "$VERSION" > "$NOTES.id.md"
fi

cp "$NEW" "$FEED/PipeStory.apk"
"$BT/apksigner" verify --print-certs "$FEED/PipeStory.apk" > "$FEED/certs.txt"
python3 tools/release_feed.py android --version "$VERSION" --apk "$FEED/PipeStory.apk" --url "http://127.0.0.1:$PORT/PipeStory.apk" \
  --apksigner-certs "$FEED/certs.txt" --notes "$NOTES" --out "$FEED/good/android-latest.json"
# the same APK, but the feed's checksum is wrong
python3 - "$FEED" <<'PY'
import json, sys
f = sys.argv[1]
d = json.load(open(f"{f}/good/android-latest.json"))
d["sha256"] = "0" * 64
json.dump(d, open(f"{f}/badhash/android-latest.json", "w"), indent=1)
PY
# the APK re-signed with a key that is not PipeStory's (feed: that file's own hash and certificate)
"$KEYTOOL" -genkeypair -keystore "$FEED/other.jks" -storepass otherpass -keypass otherpass -alias other -keyalg RSA -keysize 2048 \
  -validity 365 -dname "CN=Not PipeStory"
cp "$NEW" "$FEED/PipeStory-other.apk"
"$BT/apksigner" sign --ks "$FEED/other.jks" --ks-pass pass:otherpass --ks-key-alias other "$FEED/PipeStory-other.apk"
"$BT/apksigner" verify --print-certs "$FEED/PipeStory-other.apk" > "$FEED/certs-other.txt"
cat "$FEED/certs.txt" "$FEED/certs-other.txt"
python3 tools/release_feed.py android --version "$VERSION" --apk "$FEED/PipeStory-other.apk" --url "http://127.0.0.1:$PORT/PipeStory-other.apk" \
  --apksigner-certs "$FEED/certs-other.txt" --notes "$NOTES" --out "$FEED/badsigner/android-latest.json"
for d in good badhash badsigner; do cp "$FEED/$d/android-latest.json" "$OUT/feed-$d.json"; done

(cd "$FEED" && exec python3 -m http.server "$PORT" --bind 127.0.0.1 > "$OUT/feed-server.log" 2>&1) &
SRV=$!
for _ in $(seq 1 30); do curl -fsS "http://127.0.0.1:$PORT/good/android-latest.json" > /dev/null && break; sleep 0.5; done
curl -fsS "http://127.0.0.1:$PORT/good/android-latest.json" > /dev/null || { echo "the feed server did not start"; exit 1; }
trap 'kill $SRV 2>/dev/null || true' EXIT
adb wait-for-device
adb shell setprop debug.pipestory.test 1
python tools/android-e2e/update_test.py --old "$OLD" --feed-dir "$FEED" --port "$PORT" --out "$OUT"
