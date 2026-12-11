"""Android companion end to end (CI emulator job; docs/TESTING-ANDROID.md).

    python tools/android-e2e/android_test.py --apk app-debug.apk --sync-bin pipestory-sync \
        --home /tmp/pc-home --out android-screenshots

PC side, in this process's machine: `pipestory-sync serve` on 127.0.0.1 (the emulator
reaches it as 10.0.2.2) and the pipeline with the fake LLM. Phone side: the debug APK on
the signed release APK on a running emulator, driven through the WebView DevTools
protocol, which the app opens only when `adb shell setprop debug.pipestory.test 1` is set.

Steps: pair with the code the PC printed -> Usage Access card -> grant Usage Access ->
queue a simulated phone evening (debug-only call) and real usage (Settings app) -> save
a text note -> Sync now -> the PC inbox has the sessions and the note -> the PC builds
the day (phone-evening-scroll PC part, fake LLM) -> the phone refreshes, opens the
episode (phone apps in it) -> Settings -> unpair on the PC -> the phone asks to pair
again. Every screen is a PNG in --out with what was asserted in steps.json; any
failed assertion or console error fails the run."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import zlib
from pathlib import Path

import websocket  # websocket-client

PKG = "app.pipestory.companion"
ROOT = Path(__file__).resolve().parents[2]


class Fail(Exception):
    pass


def png_pixels(b: bytes) -> tuple[int, int, list[tuple[int, ...]]]:
    """Decode an 8-bit RGB/RGBA PNG (what Android's Bitmap.compress writes) to pixels."""
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise Fail("not a PNG")
    i, idat, w, h, depth, ct, inter = 8, b"", 0, 0, 0, 0, 0
    while i < len(b):
        n, t = int.from_bytes(b[i:i + 4], "big"), b[i + 4:i + 8]
        d = b[i + 8:i + 8 + n]
        i += 12 + n
        if t == b"IHDR":
            w, h, depth, ct, inter = int.from_bytes(d[0:4], "big"), int.from_bytes(d[4:8], "big"), d[8], d[9], d[12]
        elif t == b"IDAT":
            idat += d
    if depth != 8 or inter != 0 or ct not in (2, 6):
        raise Fail(f"unexpected PNG format (depth {depth}, colour type {ct}, interlace {inter})")
    bpp = 4 if ct == 6 else 3
    raw, stride, pos = zlib.decompress(idat), w * bpp, 0
    prev, out = bytearray(stride), bytearray()
    for _ in range(h):
        f, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            up, c = prev[x], (prev[x - bpp] if x >= bpp else 0)
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + up) & 255
            elif f == 3:
                line[x] = (line[x] + ((a + up) >> 1)) & 255
            elif f == 4:
                pp = a + up - c
                pa, pb, pc = abs(pp - a), abs(pp - up), abs(pp - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else up if pb <= pc else c)) & 255
        out += line
        prev = line
    return w, h, [tuple(out[k:k + bpp]) + ((255,) if bpp == 3 else ()) for k in range(0, len(out), bpp)]


def sh(*args: str, check: bool = True, timeout: int = 120, env=None) -> str:
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
    if check and r.returncode != 0:
        raise Fail(f"{' '.join(args)} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def adb(*args: str, **kw) -> str:
    return sh("adb", *args, **kw)


class Page:
    """A tiny CDP client for the app's WebView."""

    def __init__(self, port: int = 9222):
        self.port = port
        self.ws = None
        self.n = 0

    def connect(self, timeout: float = 90) -> None:
        end = time.time() + timeout
        last = ""
        while time.time() < end:
            sock = None
            for line in adb("shell", "cat", "/proc/net/unix", check=False).splitlines():
                m = re.search(r"@(webview_devtools_remote_\d+)", line)
                if m:
                    sock = m.group(1)
            if sock:
                adb("forward", f"tcp:{self.port}", f"localabstract:{sock}")
                try:
                    pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=5).read())
                    page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
                    if page:
                        self.ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=60, suppress_origin=True)
                        return
                except Exception as e:  # not ready yet
                    last = str(e)
            time.sleep(2)
        raise Fail(f"no WebView DevTools socket for {PKG} ({last})")

    def eval(self, expr: str, timeout: float = 60):
        """Evaluate in the page. The WebView may recycle its DevTools socket or page
        (activity restart, first-run reload): reconnect once and retry."""
        try:
            return self._eval(expr, timeout)
        except (websocket.WebSocketException, ConnectionError, OSError) as e:
            print(f"  (devtools connection lost: {type(e).__name__}; reconnecting)", flush=True)
            try:
                self.ws.close()
            except Exception:
                pass
            time.sleep(2)
            if not adb("shell", "pidof", PKG, check=False).strip():
                print("  (the app process is gone; starting it again)", flush=True)
                adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=60)
            self.connect()
            return self._eval(expr, timeout)

    def _eval(self, expr: str, timeout: float = 60):
        self.n += 1
        msg_id = self.n
        self.ws.send(json.dumps({"id": msg_id, "method": "Runtime.evaluate",
                                 "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
        end = time.time() + timeout
        while time.time() < end:
            r = json.loads(self.ws.recv())
            if r.get("id") == msg_id:
                res = r.get("result", {})
                if "exceptionDetails" in res:
                    raise Fail(f"JS error in {expr[:80]}: {res['exceptionDetails'].get('exception', {}).get('description')}")
                return res.get("result", {}).get("value")
        raise Fail(f"timeout evaluating {expr[:80]}")

    def wait(self, expr: str, what: str, timeout: float = 30):
        end = time.time() + timeout
        v = None
        while time.time() < end:
            v = self.eval(expr)
            if v:
                return v
            time.sleep(0.5)
        raise Fail(f"timed out waiting for {what}; body: {self.text()[:600]}")

    def text(self) -> str:
        return self.eval("document.body.innerText") or ""

    def click(self, label: str, root: str = "document") -> None:
        ok = self.eval(f"""(() => {{
          const b = [...{root}.querySelectorAll('button')].find(x => x.innerText.trim().replace(/\\s+/g,' ').includes({json.dumps(label)}) && !x.disabled);
          if (!b) return false; b.scrollIntoView({{block: 'center'}}); b.click(); return true; }})()""")
        if not ok:
            raise Fail(f"no enabled button {label!r}; body: {self.text()[:400]}")

    def fill(self, selector: str, value: str) -> None:
        ok = self.eval(f"""(() => {{ const e = document.querySelector({json.dumps(selector)}); if (!e) return false;
          e.value = {json.dumps(value)}; e.dispatchEvent(new Event('input', {{bubbles: true}})); return true; }})()""")
        if not ok:
            raise Fail(f"no field {selector}")

    def tap(self, selector: str) -> None:
        ok = self.eval(f"""(() => {{ const b = document.querySelector({json.dumps(selector)}); if (!b || b.disabled) return false;
          b.scrollIntoView({{block: 'center'}}); b.click(); return true; }})()""")
        if not ok:
            raise Fail(f"no enabled {selector}; body: {self.text()[:400]}")

    def phone(self, call: str, args: dict) -> dict:
        return self.eval(f"window.__TAURI_INTERNALS__.invoke('phone', {{call: {json.dumps(call)}, args: {json.dumps(args)}}})")


class Run:
    def __init__(self, a):
        self.a = a
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.steps: list[dict] = []
        self.shot_n = 0
        self.page = Page()
        self.home = Path(a.home)
        self.env = {**os.environ, "PIPESTORY_HOME": str(self.home)}

    def shot(self, name: str, asserted: list[str]) -> None:
        self.shot_n += 1
        time.sleep(0.8)  # let the page settle (no motion in the emulator, but fonts/layout)
        png = self.out / f"{self.shot_n:02d}-{name}.png"
        png.write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, check=True).stdout)
        self.steps.append({"screen": name, "png": png.name, "asserted": asserted})
        print(f"[{self.shot_n:02d}] {name}: {'; '.join(asserted)}", flush=True)

    def expect(self, cond, msg: str) -> str:
        if not cond:
            raise Fail(f"{msg}; body: {self.page.text()[:600]}")
        return msg

    def has(self, *needles: str) -> list[str]:
        # case-insensitive: innerText follows CSS text-transform (eyebrows are uppercase)
        # the screens re-render after a background sync: wait (up to 20 s) for all of them
        end = time.time() + 20
        body = ""
        while time.time() < end:
            body = (self.page.text() or "").lower()
            if all(n.lower() in body for n in needles):
                break
            time.sleep(0.5)
        return [self.expect(n.lower() in body, f"shows {n!r}") for n in needles]

    def screen(self, name: str, timeout: float = 30) -> None:
        self.page.wait(f"!!document.querySelector('[data-screen=\"{name}\"]')", f"screen {name}", timeout)

    def pipestory(self, *args: str, timeout: int = 300) -> str:
        return sh(sys.executable, "-m", "pipestory", *args, env=self.env, timeout=timeout)

    # ------------------------------------------------------------- app icons --
    def phone_icons(self, packages: set[str]) -> None:
        """0.10 phone / 0.14 PC: the launcher icon of a real installed app the phone used
        (Settings) arrives on the PC once, is a real picture, and is not sent again; then
        the phone still syncs with a PC that has no /v1/icons (a PC before 0.14)."""
        p = self.page
        idx_f = self.home / "icons" / "phone" / "index.json"
        png_f = self.home / "icons" / "phone" / "com.android.settings.png"
        end = time.time() + 60
        while time.time() < end and not png_f.exists():
            time.sleep(1)
        self.expect(png_f.exists(), "the Settings app's icon arrived on the PC (icons/phone/)")
        idx = json.loads(idx_f.read_text(encoding="utf-8"))
        ent = idx.get("com.android.settings", {})
        png = png_f.read_bytes()
        w, h, px = png_pixels(png)
        drawn = [q for q in px if q[3] > 32]
        colours = {(q[0] >> 3, q[1] >> 3, q[2] >> 3, q[3] >> 5) for q in drawn}
        print(f"  phone icon com.android.settings: {len(png)} bytes, {w}x{h}, {len(drawn)} pixels drawn, {len(colours)} colours, label {ent.get('label')!r}", flush=True)
        (self.out / "phone-icon-com.android.settings.png").write_bytes(png)
        self.expect((w, h) == (96, 96) and len(drawn) * 20 >= w * h and len(colours) >= 4, "the icon is a real 96 px picture (drawn, more than one colour)")
        import hashlib  # noqa: PLC0415
        self.expect(ent.get("sha256") == hashlib.sha256(png).hexdigest() and ent.get("label"), "the PC's index has its hash and label")
        stamp, mtime = ent.get("received_utc"), png_f.stat().st_mtime
        # a second sync sends nothing (same icon, same hash)
        r = p.phone("syncNow", {}).get("result", {})
        print(f"  second sync: {r}", flush=True)
        self.expect(not r.get("error") and r.get("sent_icons") == 0, "a second sync sends no icon")
        idx2 = json.loads(idx_f.read_text(encoding="utf-8"))
        self.expect(idx2["com.android.settings"]["received_utc"] == stamp and png_f.stat().st_mtime == mtime, "the PC's copy was not written again")
        self.old_pc(packages)

    def restart_sync(self, *extra: str) -> None:
        subprocess.run(["pkill", "-f", "pipestory-sync serve"], check=False)
        time.sleep(1)
        log = open(self.out / f"pipestory-sync{'-old-pc' if extra else '-again'}.out", "w")  # noqa: SIM115
        self.sync_proc = subprocess.Popen([self.a.sync_bin, "serve", "--home", str(self.home), "--bind", "127.0.0.1", "--port", "47823",
                                           "--advertise", "10.0.2.2", *extra], env=self.env, stdout=log, stderr=subprocess.STDOUT)
        import socket  # noqa: PLC0415
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", 47823), 0.5).close()
                return
            except OSError:
                time.sleep(0.2)
        raise Fail("pipestory-sync did not start again")

    def old_pc(self, before: set[str]) -> None:
        """New phone + old PC: the PC answers /v1/icons with 404; the sync still succeeds."""
        p = self.page
        self.restart_sync("--no-icons")
        apps = adb("shell", "cmd", "package", "query-activities", "--brief", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
        pkgs = {x.split("/")[0].strip() for x in apps.splitlines() if "/" in x}
        pick = next((x for x in ("com.android.dialer", "com.android.contacts", "com.android.deskclock", "com.android.calendar", "com.android.camera2") if x in pkgs),
                    next((x for x in sorted(pkgs) if x not in (PKG, "com.android.settings") and "launcher" not in x), None))
        self.expect(pick, f"another installed app to use ({sorted(pkgs)})")
        adb("shell", "monkey", "-p", pick, "-c", "android.intent.category.LAUNCHER", "1", timeout=60)
        time.sleep(10)
        adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=60)
        time.sleep(2)
        r = p.phone("syncNow", {}).get("result", {})
        print(f"  sync with an old PC ({pick} used): {r}", flush=True)
        self.expect(not r.get("error"), "a new phone syncs with a PC before 0.14 without an error")
        rows = [json.loads(x) for f in (self.home / "inbox" / "android").glob("android-*/usage-*.jsonl") for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
        self.expect(pick in {r["package"] for r in rows}, f"the old PC still got the phone's usage ({pick})")
        self.expect(not (self.home / "icons" / "phone" / f"{pick}.png").exists(), "the old PC got no icon")
        log = (self.home / "logs" / "sync.log").read_text(encoding="utf-8", errors="replace")
        self.expect("answered as a PC before 0.14" in log, "the phone asked for /v1/icons and got the old PC's answer")
        # back to this version's PC: the icon the old PC could not take arrives now
        self.restart_sync()
        r = p.phone("syncNow", {}).get("result", {})
        print(f"  sync with the new PC again: {r}", flush=True)
        self.expect(not r.get("error") and (self.home / "icons" / "phone" / f"{pick}.png").exists(), f"{pick}'s icon arrives once the PC knows icons")

    def voice_notes(self, day: str) -> None:
        p = self.page
        adb("shell", "pm", "grant", PKG, "android.permission.RECORD_AUDIO", check=False)
        adb("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS", check=False)
        p.tap("[data-tab=note]")
        self.screen("note")
        self.expect(p.eval("document.querySelector('#noteday').type") == "date", "the note day is a date picker")
        self.shot("id-note-day-picker", self.has("Catatan ini tentang hari apa?", "Hari ini", "Kemarin"))
        p.tap("[data-action=record]")
        p.wait("!!document.querySelector('[data-testid=recording]') || !!document.querySelector('[role=alert]')", "the recording to start", 20)
        alert = p.eval("document.querySelector('[role=alert]')?.innerText || ''")
        if alert:
            # the emulator has no microphone (-noaudio): the rest needs one
            print(f"  recording did not start on this emulator: {alert}", flush=True)
            self.shot("id-note-no-mic", [alert[:120]])
        else:
            time.sleep(3)
            dump = adb("shell", "dumpsys", "activity", "services", f"{PKG}/.RecordService", check=False)
            self.expect("RecordService" in dump and "isForeground=true" in dump, "the recording runs in a foreground service")
            print("  " + "\n  ".join(l.strip() for l in dump.splitlines() if re.search(r"isForeground|[Tt]ype", l)), flush=True)
            # dumpsys prints the type as a hex mask (microphone = 0x80) or by name, depending on the version
            m = re.search(r"(?i)(?:foregroundServiceType|types?)=(?:0x)?([0-9a-f]{2,8})\b", dump)
            if m:
                self.expect(int(m.group(1), 16) & 0x80, f"of type microphone ({m.group(0)})")
            else:
                print("  (dumpsys shows no service type on this Android version; the manifest declares microphone)", flush=True)
            adb("shell", "cmd", "statusbar", "expand-notifications", check=False)
            time.sleep(2)
            notif = adb("shell", "dumpsys", "notification", "--noredact", check=False)
            self.shot("id-recording-notification", [self.expect("Lagi rekam note" in notif, "the notification says Lagi rekam note (the UI's language)")])
            adb("shell", "cmd", "statusbar", "collapse", check=False)
            time.sleep(1)
            # B1: leaving the Note tab keeps the recording; the pill leads back
            p.tap("[data-tab=episodes]")
            p.wait("!!document.querySelector('[data-testid=rec-pill]')", "the recording pill")
            self.shot("id-recording-pill", self.has("Lagi rekam"))
            self.expect(p.phone("recordStatus", {})["recording"], "still recording after leaving the Note tab")
            p.tap("[data-testid=rec-pill]")
            self.screen("note")
            p.wait("!!document.querySelector('[data-testid=recording]')", "the recording on the Note screen")
            p.click("Hentikan")
            p.wait("!!document.querySelector('[data-testid=saved-voice]')", "the saved voice note")
            dump = adb("shell", "dumpsys", "activity", "services", f"{PKG}/.RecordService", check=False)
            self.expect("isForeground=true" not in dump, "the service stopped with the recording")
            self.shot("id-voice-saved", self.has("Terekam"))
        # B4: a note the PC refuses (400) moves aside as "gagal dikirim"; the sync goes on
        q = p.phone("testQueueNote", {"note": {"note_id": "e2e-refused", "kind": "bogus", "story_date": day, "recorded_utc": "2026-01-01T00:00:00Z"}})
        print(f"  queued a note the PC refuses: queued_notes={q['state'].get('queued_notes')} failed_notes={q['state'].get('failed_notes')}", flush=True)
        r = p.phone("syncNow", {})
        print(f"  sync with a refused note: {r.get('result')} failed_notes={r['state'].get('failed_notes')}", flush=True)
        pend = p.eval("window.__TAURI_INTERNALS__.invoke('phone', {call: 'pendingNotes', args: {}}).then(r => JSON.stringify(r))")
        print(f"  pending on the phone: {pend}", flush=True)
        self.expect(not r["result"].get("error"), "the sync goes on past a refused note")
        self.expect('"e2e-refused"' in (pend or "") and '"failed":true' in (pend or ""), "the refused note is kept as failed")
        p.tap("[data-tab=episodes]")
        p.tap("[data-tab=note]")
        self.screen("note")
        p.wait("!!document.querySelector('[data-testid=failed-note]')", "the refused note in the list", 20)
        p.eval("document.querySelector('[data-testid=failed-note]').scrollIntoView({block: 'center'})")
        self.shot("id-note-failed", self.has("Gagal dikirim", "Coba lagi", "Hapus"))
        p.click("Hapus")
        p.wait("!document.querySelector('[data-testid=failed-note]')", "the refused note deleted")
        p.tap("[data-tab=sync]")
        self.screen("sync")

    # ------------------------------------------------------------------ steps --
    def main(self) -> None:
        a, p = self.a, self.page
        day = a.date
        pair_code = Path(a.pair_file).read_text(encoding="utf-8").strip()
        self.expect(pair_code.startswith("pipestory-pair:v1?h=10.0.2.2&"), "the PC printed a pairing code for 10.0.2.2")

        adb("install", "-r", a.apk, timeout=240)
        adb("shell", "appops", "set", PKG, "GET_USAGE_STATS", "default", check=False)
        adb("shell", "am", "force-stop", PKG)
        adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=60)
        p.connect()

        # 1. pair screen
        self.screen("pair", 60)
        self.shot("pair", self.has("Pair with your PC", "Scan the QR code", "Enter code instead", "No cloud, no account"))
        p.click("Enter code instead")
        p.fill("#paircode", "pipestory-pair:v1?h=10.0.2.2&p=1&s=00&f=00")
        p.click("Pair")
        p.wait("document.body.innerText.includes('The pairing code is incomplete.')", "a refused bad code")
        self.shot("pair-bad-code", self.has("The pairing code is incomplete."))
        p.fill("#paircode", pair_code)
        p.click("Pair")
        self.screen("episodes", 60)
        log = (self.home / "logs" / "sync.log").read_text(encoding="utf-8")
        self.expect(re.search(r"paired android-[0-9a-f]{16} \(", log), "the PC logged the pairing")
        devs = json.loads(sh(a.sync_bin, "devices", "--home", str(self.home)))
        self.expect(len(devs) == 1 and devs[0]["device_id"].startswith("android-"), "the PC lists one paired phone")
        p.wait("!!document.querySelector('[data-testid=usage-card]')", "the Usage Access card")
        p.wait("document.body.innerText.includes('No episodes yet')", "the first sync to finish", 60)
        self.shot("episodes-empty-usage-card", self.has("Home", "Library", "Add your phone time to the story?", "Open Usage Access", "No episodes yet")
                  + [f"PC lists {devs[0]['name']}"])

        # 2. the user allows Usage Access (system settings page; granted with appops here)
        adb("shell", "appops", "set", PKG, "GET_USAGE_STATS", "allow")
        # real usage: the Settings app in front for a while
        adb("shell", "am", "start", "-W", "-a", "android.settings.SETTINGS", timeout=60)
        time.sleep(12)
        adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=60)
        time.sleep(2)
        st = p.phone("state", {})
        self.expect(st["paired"] and st["usage_access"], "the phone is paired and has Usage Access")
        q = p.phone("simulateDay", {"date": day, "offset_min": 420})
        self.expect(q["queued"] == 15, "15 simulated phone sessions queued (test hook)")

        # 3. a text note
        p.tap("[data-tab=note]")
        self.screen("note")
        p.fill("#noteday", day)
        p.fill("#notetext", "The long scroll was after a hard day; the 95 minutes was lunch with the team.")
        p.click("Save text note")
        # a stable test id, not the words (they changed in #44: "Saved on phone · waiting for PC")
        p.wait("!!document.querySelector('[data-testid=note-saved]')", "the saved note")
        self.shot("note", self.has("Your voice completes the story", "Record", "Text note", "Saved on phone"))

        # 4. sync
        p.tap("[data-tab=sync]")
        self.screen("sync")
        p.click("Sync now")
        p.wait("document.body.innerText.includes('Sent ')", "the sync result", 90)
        m = re.search(r"Sent \d+ app sessions and \d+ notes", p.text())
        # saving the note already started a background sync, so this one may send nothing:
        # what counts is that nothing is left waiting and the PC has everything (below)
        p.wait("document.querySelector('[data-testid=queued]')?.innerText === '0 app sessions · 0 notes'", "an empty queue", 60)
        self.shot("sync", self.has("Sync", "Last sync", "just now", "0 app sessions · 0 notes") + [m.group(0) if m else "sync ran"])

        inbox = list((self.home / "inbox" / "android").glob("android-*/usage-*.jsonl"))
        rows = [json.loads(x) for f in inbox for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
        pk = {r["package"] for r in rows}
        self.expect({"com.instagram.android", "com.zhiliaoapp.musically", "com.google.android.youtube"} <= pk, "the PC inbox has the phone apps")
        self.expect("com.android.settings" in pk, "real UsageStatsManager data arrived (Settings app)")
        self.expect(all(set(r) >= {"id", "device_id", "package", "start_ms", "end_ms"} and "title" not in r for r in rows), "no titles or content in phone events")
        # docs/NOTES_FORMAT.md: media/<story_date>/note-<recorded>-<hex>.json, v1 keys
        notes = list((self.home / "media" / day).glob("note-*.json"))
        self.expect(len(notes) == 1, f"the note is in media/{day}/")
        nd = json.loads(notes[0].read_text(encoding="utf-8"))
        self.expect(re.fullmatch(r"note-\d{8}T\d{6}Z-[0-9a-f]{8,}\.json", notes[0].name), "note file name follows NOTES_FORMAT")
        self.expect(nd["v"] == 1 and nd["kind"] == "text" and nd["source"] == "android" and nd["story_date"] == day
                    and nd["note_id"] == f"{nd['device_id']}-{notes[0].stem[5:]}" and "lunch with the team" in nd["text"], "note JSON v1 keys")

        self.phone_icons(pk)

        # 5. the PC builds the day (fake LLM) with the phone's evening in it
        print(self.pipestory("simulate", "--scenario", "phone-evening-scroll", "--date", day, "--no-phone"), flush=True)
        env_chrome = {**self.env, "PIPESTORY_CHROME_USER_DATA": str(self.home / "sim-chrome" / "User Data")}
        out = sh(sys.executable, "-m", "pipestory", "run", "--date", day, "--force", env=env_chrome, timeout=600)
        print(out, flush=True)
        self.expect(re.search(r"ingest_android\s+ok\s+in=\d+\s+out=(1[5-9]|[2-9]\d)", out), "ingest_android took the 15 simulated phone sessions of the day")
        ep = json.loads((self.home / "episodes" / f"{day}.json").read_text(encoding="utf-8"))
        names = [x["name"] for x in ep.get("phone_top_apps", [])]
        self.expect({"TikTok", "YouTube", "Instagram"} <= set(names), f"episode has the phone's top apps ({names})")
        self.expect(any(s["label"] == "on the phone" for s in ep["stats"]), "episode stats include phone time")
        beats = {b["type"] for b in ep["beats"]}
        self.expect({"spiral", "post_credits"} <= beats, f"phone beats in the episode ({sorted(beats)})")
        # M7: the PC builds the day's mode pages (as when the owner opens the tabs on the PC)
        for m in ("data", "portfolio", "learner", "balance"):
            doc = json.loads(self.pipestory("mode", "build", "--date", day, "--mode", m).strip().splitlines()[-1])
            self.expect(doc.get("mode") == m, f"the PC built the {m} page")
        data_page = json.loads((self.home / "episodes" / "modes" / f"{day}.data.json").read_text(encoding="utf-8"))
        self.expect(any(x["key"] == "phone" for x in data_page["metrics"]), "phone time is a Data metric")

        # 6. the phone reads it
        p.tap("[data-tab=episodes]")
        self.screen("episodes")
        # the tab syncs once by itself when it opens; Refresh is disabled until that finishes
        p.wait("[...document.querySelectorAll('button')].some(b => b.innerText.trim() === 'Refresh' && !b.disabled)", "Refresh enabled", 90)
        p.click("Refresh")
        p.wait("document.body.textContent.includes('Episode 1')", "the episode in the list", 90)
        self.shot("episodes", self.has("Episode 1", ep["title"]))
        p.eval("document.querySelector('.eplist [data-testid=feed-card] .cbody').click()")
        self.screen("reader")
        p.wait("!!document.querySelector('[data-testid=episode] h1')", "the episode title")
        self.expect(p.eval("document.querySelector('[data-testid=episode] h1').innerText") == ep["title"], "reader shows the episode title")
        self.expect(not p.eval("!!document.querySelector('[aria-label=\"Narrator voice\"]')"), "no voice switch on the phone")
        self.shot("reader", self.has(ep["title"], "Previously on PipeStory", "on the phone", "On the phone", "TikTok"))
        p.eval("document.querySelector('.chapter')?.scrollIntoView({block: 'start'})")
        self.shot("reader-acts", self.has(ep["acts"][0]["heading"]))
        p.eval("document.querySelector('.next')?.scrollIntoView({block: 'start'})")
        self.shot("reader-next-time", self.has("Next time, on PipeStory", "Add a note to this episode"))
        # F2/I1: rate the episode on the phone; the tap shows at once, waits for the PC and arrives with the next sync
        p.eval("document.querySelector('[data-testid=rating]')?.scrollIntoView({block: 'center'})")
        p.tap("[data-testid=rate-no]")
        p.wait("!!document.querySelector('[data-testid=rate-reasons]')", "the reasons after a 'no'")
        p.tap("[data-testid=reason-too_long]")
        p.wait("(document.querySelector('[data-testid=rate-thanks]')?.innerText || '').includes('Waiting for the PC')", "the rating waiting for the PC")
        self.shot("reader-rating", self.has("Does this feel like your day?", "Too long", "Waiting for the PC"))
        p.phone("syncNow", {})
        got = json.loads(self.pipestory("ratings", "get", "--date", day).strip().splitlines()[-1])["rating"]
        self.expect(got and got["rating"] == "no" and got["reasons"] == ["too_long"], f"the PC has the phone's rating ({got})")
        # M7: the PC's mode pages as read-only tabs
        p.eval("window.scrollTo(0, 0)")
        p.wait("!!document.querySelector('[data-testid=mode-tab-data]')", "the mode tabs (pages synced from the PC)", 60)
        self.shot("reader-mode-tabs", self.has("Story", "Data", "Portfolio", "Learner", "Balance"))
        for m, needles in (("data", ["The numbers", "Phone time", "Hour by hour"]), ("portfolio", ["What you built", "Open PipeStory on the PC"]),
                           ("balance", ["Your rhythm", "on the phone"])):
            p.eval(f"document.querySelector('[data-testid=mode-tab-{m}]').click()")
            p.wait(f"!!document.querySelector('[data-testid=mode-page-{m}]')", f"the {m} page", 30)
            p.eval("window.scrollTo(0, 0)")
            self.expect(not p.eval("!!document.querySelector('[data-testid=pf-confirm], [data-testid=review-remembered], [data-testid=mode-regenerate]')"),
                        "read-only on the phone")
            self.shot(f"reader-mode-{m}", self.has(*needles))
        p.eval("document.querySelector('[data-testid=mode-tab-story]').click()")
        p.wait("!!document.querySelector('[data-testid=episode] h1')", "back to the story")
        p.click("All episodes")
        self.screen("episodes")

        # 7. settings
        # 0.8: the drawer (same places as the desktop sidebar, the cast, the PC) and the Library
        p.tap("[data-action=menu]")
        p.wait("!!document.querySelector('.pdrawer')", "the drawer")
        self.shot("drawer", self.has("Home", "Library", "Cast", "Sync"))
        p.eval("document.querySelector('.pdrawer .rest').click()")
        p.tap("[data-tab=library]")
        self.screen("library")
        self.shot("library", self.has("Library", "Episodes you starred on your PC"))
        p.tap("[data-tab=settings]")
        self.screen("settings")
        p.eval("document.querySelectorAll('[data-screen=settings] details').forEach(d => { d.open = true; })")  # Settings sections are collapsible
        self.expect(p.eval("document.querySelector('[data-testid=usage-access]').innerText") == "on", "Usage Access shows on")
        self.shot("settings", self.has("Pause phone tracking", "Usage Access", "What is collected", "Never collected", "Unpair from this PC"))
        p.eval("document.querySelector('[data-testid=collected]').scrollIntoView({block: 'start'})")
        self.shot("settings-collected", self.has("notification or message content", "Everything goes only to your paired PC"))

        # 8. Indonesian (docs/I18N.md): the PC writes its stories in Indonesian with the owner's
        # own storyteller; the phone is switched to Indonesian in its Settings
        souls = self.home / "souls"
        souls.mkdir(parents=True, exist_ok=True)
        (souls / "mbak-senja.md").write_text((ROOT / "tools" / "eval_souls" / "mbak-senja.md").read_text(encoding="utf-8"), encoding="utf-8")
        toml = self.home / "pipestory.toml"
        toml.write_text(re.sub(r"(?ms)^\[language\]\n.*?(?=^\[|\Z)", "", toml.read_text(encoding="utf-8")) + '\n[language]\napp = "en"\nstories = "id"\n', encoding="utf-8")
        print(sh(sys.executable, "-m", "pipestory", "episode", "--date", day, "--voice", "mbak-senja", "--force", "--no-toast", env=env_chrome, timeout=600), flush=True)
        ep = json.loads((self.home / "episodes" / f"{day}.json").read_text(encoding="utf-8"))
        self.expect(ep["language"] == "id" and (ep.get("soul") or {}).get("name") == "Mbak Senja", "the PC wrote the episode in Indonesian with the soul")
        p.eval("(() => { const s = document.querySelector('#phonelang'); s.value = 'id'; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        p.wait("document.querySelector('[data-screen=settings] h1')?.innerText === 'Pengaturan'", "the phone in Indonesian")
        p.eval("document.querySelectorAll('[data-screen=settings] details').forEach(d => { d.open = true; })")
        self.shot("id-settings", self.has("Pengaturan", "Bahasa", "Jeda pencatatan HP", "Akses Penggunaan", "Apa yang dikumpulkan", "Putuskan dari PC ini"))
        p.tap("[data-tab=episodes]")
        self.screen("episodes")
        p.wait("!!document.querySelector('[data-action=refresh]:not([disabled])')", "Segarkan enabled", 90)
        p.tap("[data-action=refresh]")
        p.wait(f"document.body.textContent.includes({json.dumps(ep['title'])})", "the Indonesian episode in the list", 90)
        self.shot("id-episodes", self.has("Episode", "Segarkan", ep["title"], "Diceritakan oleh Mbak Senja"))
        p.eval("document.querySelector('.eplist [data-testid=feed-card] .cbody').click()")
        self.screen("reader")
        p.wait(f"document.querySelector('[data-testid=episode] h1')?.innerText === {json.dumps(ep['title'])}", "the Indonesian episode")
        self.shot("id-reader", self.has(ep["title"], "Sebelumnya di PipeStory", "Diceritakan oleh Mbak Senja", "Di HP", "Semua episode"))
        p.eval("document.querySelector('.next')?.scrollIntoView({block: 'start'})")
        self.shot("id-reader-next-time", self.has("Di episode berikutnya", "Tambah catatan ke episode ini"))
        p.click("Semua episode")
        self.screen("episodes")
        p.tap("[data-tab=note]")
        self.screen("note")
        self.shot("id-note", self.has("Suaramu melengkapi cerita", "Catatan suara", "Catatan teks", "Simpan catatan teks"))
        p.tap("[data-tab=sync]")
        self.screen("sync")
        self.shot("id-sync", self.has("Sinkron", "Sinkron terakhir", "Menunggu", "Sinkron sekarang"))

        # 8b. voice notes (in Indonesian): the day picker, a recording in the microphone service with its
        # notification, the tab bar pill after leaving the Note tab, and a note the PC refuses
        self.voice_notes(day)

        # 9. unpair on the PC: the phone's token stops working, it asks to pair again (in Indonesian)
        print(sh(a.sync_bin, "unpair", devs[0]["device_id"], "--home", str(self.home)), flush=True)
        p.tap("[data-action=sync-now]")
        self.screen("pair", 60)
        self.shot("id-unpaired-on-pc", self.has("HP ini sudah diputus dari PC", "Pasangkan dengan PC-mu", "Pindai kode QR"))

        errs = p.eval("JSON.stringify(window.__pipestoryErrors || [])")
        (self.out / "console-errors.json").write_text(errs or "[]", encoding="utf-8")
        self.expect(json.loads(errs or "[]") == [], f"no console errors ({errs})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apk", required=True)
    ap.add_argument("--sync-bin", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--pair-file", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", default="android-screenshots")
    a = ap.parse_args()
    r = Run(a)
    code = 0
    try:
        r.main()
        print("ANDROID E2E PASSED", flush=True)
    except Exception as e:  # noqa: BLE001 - every failure gets a screenshot and the log
        code = 1
        if not isinstance(e, Fail):
            import traceback  # noqa: PLC0415

            traceback.print_exc()
        print(f"ANDROID E2E FAILED: {type(e).__name__}: {e}", flush=True)
        try:
            r.shot("failure", [str(e)[:300]])
        except Exception:
            pass
    finally:
        subprocess.run(["pkill", "-f", "pipestory-sync serve"], check=False)  # also one this test restarted
        (r.out / "steps.json").write_text(json.dumps(r.steps, indent=1), encoding="utf-8")
        try:
            (r.out / "logcat.txt").write_text(sh("adb", "logcat", "-d", "-t", "3000", check=False), encoding="utf-8")
        except Exception:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
