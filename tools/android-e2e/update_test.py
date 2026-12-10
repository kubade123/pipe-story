"""Android companion: updates without the Play Store, end to end (CI emulator job
`android update e2e`; docs/RELEASING.md).

    python tools/android-e2e/update_test.py --old old.apk --feed-dir feed --port 8766 --out android-update-screenshots

The OLD APK (versionCode 1, the release key) is installed; the feed is served on the
host and reached from the emulator as 127.0.0.1 through `adb reverse`. Feeds:
`badhash/` (the APK with a wrong SHA-256), `badsigner/` (the APK re-signed with another
key, its own hash and certificate in the feed) and `good/` (this commit's release APK).
The app must show the update, refuse both bad downloads with a clear message, explain the
one-time "Install unknown apps" step, then hand the verified APK to Android's installer,
whose confirmation is tapped here; afterwards the new versionCode is installed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from android_test import PKG, ROOT, Fail, Page, adb  # noqa: E402


class Run:
    def __init__(self, a):
        self.a = a
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.page = Page(9223)
        self.steps: list[dict] = []
        self.n = 0

    def shot(self, name: str, asserted: list[str]) -> None:
        self.n += 1
        time.sleep(0.8)
        png = self.out / f"{self.n:02d}-{name}.png"
        png.write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, check=True).stdout)
        self.steps.append({"screen": name, "png": png.name, "asserted": asserted})
        print(f"[{self.n:02d}] {name}: {'; '.join(asserted)}", flush=True)

    def ok(self, cond, msg: str) -> str:
        if not cond:
            raise Fail(f"{msg}; body: {self.page.text()[:500]}")
        return msg

    def state(self) -> dict:
        return self.page.phone("updateState", {})

    def wait_stage(self, want: set[str], timeout: float = 180) -> dict:
        end = time.time() + timeout
        st = {}
        while time.time() < end:
            st = self.state()
            if st.get("stage") in want:
                return st
            time.sleep(0.5)
        raise Fail(f"stage {st.get('stage')} (error {st.get('error')}), expected one of {sorted(want)}")

    def use_feed(self, name: str) -> dict:
        self.page.phone("updateSetFeed", {"url": f"http://127.0.0.1:{self.a.port}/{name}/android-latest.json"})
        st = self.page.phone("updateCheck", {"manual": True})
        # the banner reads the shared state; refresh it like a return to the app does
        self.page.eval("document.dispatchEvent(new Event('visibilitychange'))")
        return st

    def installed_code(self) -> int:
        m = re.search(r"versionCode=(\d+)", adb("shell", "dumpsys", "package", PKG, check=False))
        return int(m.group(1)) if m else -1

    def tap_text(self, *labels: str, timeout: float = 60) -> str:
        """Tap a button of the system installer dialog (uiautomator)."""
        end = time.time() + timeout
        while time.time() < end:
            adb("shell", "uiautomator", "dump", "/sdcard/ui.xml", check=False)
            xml = adb("shell", "cat", "/sdcard/ui.xml", check=False)
            for lab in labels:
                for m in re.finditer(r'<node [^>]*text="([^"]*)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml):
                    if m.group(1).strip().lower() == lab.lower():
                        x = (int(m.group(2)) + int(m.group(4))) // 2
                        y = (int(m.group(3)) + int(m.group(5))) // 2
                        adb("shell", "input", "tap", str(x), str(y))
                        return m.group(1)
            time.sleep(1)
        raise Fail(f"no {labels} button in the system dialog")

    def main(self) -> None:
        a, p = self.a, self.page
        good = json.loads((Path(a.feed_dir) / "good" / "android-latest.json").read_text(encoding="utf-8"))
        adb("uninstall", PKG, check=False)
        adb("install", a.old, timeout=240)
        old_code = self.installed_code()
        self.ok(0 < old_code < good["versionCode"], f"old versionCode {old_code} installed (feed offers {good['versionCode']})")
        adb("reverse", f"tcp:{a.port}", f"tcp:{a.port}")
        adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=60)
        p.connect()
        p.wait("!!document.querySelector('[data-screen=\"pair\"]')", "the app", 60)
        self.ok(not self.state()["can_install"], "Install unknown apps is not allowed yet")

        # 1. a wrong checksum
        st = self.use_feed("badhash")
        self.ok(st["available"] and st["available"]["version_code"] == good["versionCode"],
                f"the feed's version is offered (last_error {st.get('last_error')}, current {st.get('current_code')})")
        p.wait("!!document.querySelector('[data-testid=update-banner]')", "the update banner")
        # the banner is there before its text (the version) is: wait for the text, not just the element
        p.wait(f"document.body.innerText.includes('Update available: PipeStory {good['version']}')", "the banner's text", 30)
        self.shot("update-available", [self.ok(f"Update available: PipeStory {good['version']}" in p.text(), "banner: Update available"),
                                       self.ok("Download & install" in p.text(), "Download & install")])
        p.tap("[data-action=update-notes]")
        notes = p.eval("document.querySelector('[data-testid=update-notes]').innerText") or ""
        # the first bold headline of the notes the feed carries (run-update-test.sh writes them when the
        # repo has no docs/releases/v<ver>-android-preview.*: release notes are made at release time now)
        md = good["notes"]
        headline = re.search(r"\*\*(.+?)\*\*", md).group(1).rstrip(".")
        self.shot("update-whats-new", [self.ok(headline in notes, f"What's new (release notes: {headline!r})"),
                                       self.ok("*" not in notes and "*" not in p.text(), "no Markdown asterisks shown"),
                                       self.ok(p.eval("!!document.querySelector('[data-testid=update-notes] li b')"), "bold rendered as bold")])
        p.tap("[data-action=update-download]")
        st = self.wait_stage({"error", "verified", "needs_permission"})
        p.wait("!!document.querySelector('[data-testid=update-error]')", "the refusal")
        self.shot("refused-wrong-hash", [self.ok(st["stage"] == "error" and "err.hash" in (st["error"] or ""), f"refused: hash ({st['error']})"),
                                         self.ok("does not match its checksum" in p.text(), "clear message")])

        # 2. another signing key (the feed is self-consistent: hash and certificate of that file)
        self.use_feed("badsigner")
        p.wait("!!document.querySelector('[data-action=update-download]')", "Download & install")
        p.tap("[data-action=update-download]")
        st = self.wait_stage({"error", "verified", "needs_permission"})
        p.wait("document.body.innerText.includes(\"PipeStory's key\")", "the refusal")
        self.shot("refused-wrong-signer", [self.ok("*" not in p.text(), "no Markdown asterisks shown"),
                                           self.ok(st["stage"] == "error" and "err.signer" in (st["error"] or ""), f"refused: signer ({st['error']})"),
                                           self.ok(self.installed_code() == old_code, "nothing installed")])

        # 3. the real one: verified, then the one-time Install unknown apps step
        self.use_feed("good")
        p.wait("!!document.querySelector('[data-action=update-download]')", "Download & install")
        p.tap("[data-action=update-download]")
        st = self.wait_stage({"needs_permission", "error"}, 300)
        self.ok(st["stage"] == "needs_permission", f"verified, needs the permission ({st.get('error')})")
        p.wait("!!document.querySelector('[data-testid=update-permission]')", "the explanation")
        self.shot("install-unknown-apps-step", [self.ok("One-time step" in p.text(), "explains the one-time step"),
                                                self.ok("Checked: the download is intact and signed by PipeStory." in p.text(), "says it was checked")])
        # Indonesian, same state
        p.eval("localStorage.setItem('pipestory.lang', 'id'); location.reload()")
        time.sleep(3)
        p.wait("!!document.querySelector('[data-testid=update-banner]')", "the banner after reload")
        self.shot("id-update-banner", [self.ok("Ada pembaruan" in p.text(), "ID: Ada pembaruan")])
        p.eval("localStorage.setItem('pipestory.lang', 'en'); location.reload()")
        time.sleep(3)

        # 4. the user allows it in Android's settings; Android's installer asks; confirmed
        adb("shell", "appops", "set", PKG, "REQUEST_INSTALL_PACKAGES", "allow")
        self.ok(self.state()["can_install"], "Install unknown apps allowed")
        p.wait("!!document.querySelector('[data-action=update-install-again], [data-action=update-download]')", "the install button")
        p.tap("[data-action=update-install-again], [data-action=update-download]")
        time.sleep(4)
        focus = adb("shell", "dumpsys", "window", "displays", check=False) + adb("shell", "dumpsys", "activity", "activities", check=False)
        self.ok(re.search(r"packageinstaller|PackageInstaller", focus), "Android's install confirmation is shown")
        self.shot("android-confirms", ["the system installer asks the user"])
        tapped = self.tap_text("Update", "Install", "Perbarui", "Instal")
        end = time.time() + 180
        while time.time() < end and self.installed_code() != good["versionCode"]:
            time.sleep(2)
        self.ok(self.installed_code() == good["versionCode"], f"versionCode {good['versionCode']} installed after tapping {tapped}")
        adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=60)
        p.connect()
        p.wait("!!document.querySelector('[data-screen]')", "the updated app")
        st = self.state()
        self.shot("updated", [self.ok(st["current"] == good["version"], f"the app is {good['version']}"),
                              self.ok(not st["available"], "no update offered any more")])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--feed-dir", required=True)
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--out", default="android-update-screenshots")
    r = Run(ap.parse_args())
    code = 0
    try:
        r.main()
        print("ANDROID UPDATE E2E PASSED", flush=True)
    except Exception as e:  # noqa: BLE001
        code = 1
        import traceback  # noqa: PLC0415

        traceback.print_exc()
        print(f"ANDROID UPDATE E2E FAILED: {type(e).__name__}: {e}", flush=True)
        try:
            r.shot("failure", [str(e)[:300]])
        except Exception:  # noqa: BLE001
            pass
    finally:
        (r.out / "steps.json").write_text(json.dumps(r.steps, indent=1), encoding="utf-8")
        (r.out / "logcat.txt").write_text(subprocess.run(["adb", "logcat", "-d", "-t", "3000"], capture_output=True, text=True).stdout, encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
