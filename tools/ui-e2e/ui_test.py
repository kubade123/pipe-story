"""End-to-end test of the INSTALLED PipeStory app on Windows (CI: windows-latest).

Drives pipestory-app.exe through WebDriver (Selenium + msedgedriver). Default in CI:
--attach-port, which starts the app with WebView2's remote debugging port open and
attaches msedgedriver to it. Without it, tauri-driver on port 4444 is used.
Run after a silent install:

    python tools/ui-e2e/ui_test.py --attach-port 9223 --edgedriver C:\\path\\msedgedriver.exe --out ui-screenshots

Every step saves a PNG in --out; console errors (collected by the app in
window.__pipestoryErrors, see app/src/lib/errors.ts) go to console-errors.json
and fail the test. Storyteller: the wizard picks "No LLM"; the test then switches
[llm] to the `fake` provider in pipestory.toml (not offered in the UI), so no
real LLM is ever called."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.options import ArgOptions
from selenium.webdriver.support.ui import WebDriverWait

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "PipeStory"


class UiTest:
    def __init__(self, app: str, out: Path, driver_url: str, edgedriver: str = "", port: int = 0):
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.n = 0
        self.errors: list[dict] = []
        self.steps: list[dict] = []
        self.proc = None
        if port:
            self.d = self.attach(app, edgedriver, port)
        else:
            opts = ArgOptions()
            opts.set_capability("browserName", "wry")
            opts.set_capability("tauri:options", {"application": app})
            self.d = webdriver.Remote(command_executor=driver_url, options=opts)
        self.d.implicitly_wait(0)

    def attach(self, app: str, edgedriver: str, port: int):
        """Start the app ourselves with WebView2's remote debugging port open and
        attach msedgedriver to it (debuggerAddress). Same WebDriver commands as
        tauri-driver, without its launch handshake."""
        import urllib.request

        from selenium.webdriver.edge.options import Options as EdgeOptions
        from selenium.webdriver.edge.service import Service as EdgeService

        env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}")
        self.proc = subprocess.Popen([app], env=env)
        url = f"http://127.0.0.1:{port}/json/version"
        deadline = time.time() + 60
        while True:
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    print(f"  WebView2 DevTools: {json.loads(r.read()).get('Browser')}")
                    break
            except OSError:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"the app exited with code {self.proc.returncode} before opening the debugging port")
                if time.time() > deadline:
                    raise RuntimeError(f"no WebView2 debugging port on {port} after 60 s")
                time.sleep(0.5)
        opts = EdgeOptions()
        opts.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
        d = webdriver.Edge(service=EdgeService(executable_path=edgedriver) if edgedriver else None, options=opts)
        # attach to the app page, not a DevTools or service worker target
        for h in d.window_handles:
            d.switch_to.window(h)
            if d.current_url.startswith(("tauri:", "http://tauri.localhost", "https://tauri.localhost")):
                break
        print(f"  attached to {d.current_url}")
        return d

    # ------------------------------------------------------------ helpers --
    def shot(self, name: str) -> None:
        self.n += 1
        p = self.out / f"{self.n:02d}-{name}.png"
        try:
            self.d.save_screenshot(str(p))
        except WebDriverException as e:
            print(f"  (screenshot {p.name} failed: {e.msg})")
        self.collect_errors(name)
        self.steps.append({"step": self.n, "name": name, "png": p.name})
        print(f"[{self.n:02d}] {name}", flush=True)

    def collect_errors(self, step: str) -> None:
        try:
            errs = self.d.execute_script("const e = window.__pipestoryErrors || []; window.__pipestoryErrors = []; return e;") or []
        except WebDriverException:
            errs = []
        for e in errs:
            self.errors.append({"step": step, "error": e})

    def wait(self, fn, timeout=20, what="condition"):
        try:
            return WebDriverWait(self.d, timeout, poll_frequency=0.25).until(lambda d: fn())
        except TimeoutException as e:
            raise AssertionError(f"timed out after {timeout}s waiting for {what}") from e

    def css(self, sel: str):
        return self.d.find_elements(By.CSS_SELECTOR, sel)

    def one(self, sel: str, timeout=20):
        return self.wait(lambda: (self.css(sel) or [None])[0], timeout, sel)

    def button(self, text: str, scope: str = "", timeout=20):
        xp = f"{scope}//button[normalize-space()={json.dumps(text)}]"
        return self.wait(lambda: next((b for b in self.d.find_elements(By.XPATH, xp) if b.is_displayed()), None), timeout, f"button '{text}'")

    def click(self, el) -> None:
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
        el.click()

    def type_into(self, sel: str, text: str) -> None:
        el = self.one(sel)
        self.click(el)
        el.send_keys(Keys.CONTROL, "a")
        el.send_keys(Keys.DELETE)
        if text:
            el.send_keys(text)

    def text(self, sel: str) -> str:
        return " ".join(e.text for e in self.css(sel))

    def h1(self) -> str:
        return self.one("h1").text.strip()

    def shown(self, sel: str) -> list:
        return [e for e in self.css(sel) if e.is_displayed()]

    def expect(self, checks: dict, timeout=5, what="content") -> None:
        """{css selector: minimum number of VISIBLE elements}; fails with what is missing."""
        try:
            self.wait(lambda: all(len(self.shown(k)) >= n for k, n in checks.items()), timeout, what)
        except AssertionError:
            have = {k: len(self.shown(k)) for k in checks}
            raise AssertionError(f"{what}: expected at least {checks}, visible {have}") from None

    def no_active_nav(self) -> None:
        tabs = self.css('nav[aria-label="Sections"]')
        active = [b.text for b in self.css('nav[aria-label="Sections"] button[aria-current="true"]')]
        assert not tabs or not active, f"the wizard shows section tabs with {active} active"

    # -------------------------------------------------------------- steps --
    def wizard(self) -> None:
        self.one('section[aria-label="First-time setup"]', 30)
        self.wait(lambda: self.h1() == "Storyteller", what="wizard step 1")
        # the choices come with the step, not seconds later (2 s for rendering only)
        self.expect({"label.choice": 4}, 2, "storyteller choices on step 1")
        labels = [e.text.split("\n")[0] for e in self.shown("label.choice")]
        assert any("No LLM" in t for t in labels) and any("Ollama" in t for t in labels), labels
        self.expect({".savebar button.primary": 1}, 2, "Next button")
        self.no_active_nav()
        self.shot("wizard-1-storyteller")
        # the radio itself is visually hidden; the user clicks its label card
        self.click(self.wait(lambda: (self.d.find_elements(By.XPATH, "//label[.//input[@name='provider' and @value='none']]") or [None])[0], 20, "No LLM choice"))
        self.wait(lambda: self.one('input[name="provider"][value="none"]').is_selected(), 10, "No LLM selected")
        self.button("Next").click()
        self.wait(lambda: self.h1() == "About you", what="wizard step 2")
        self.expect({"#p-name": 1, "#p-role": 1, "#p-city": 1, "#p-goal": 1, "#p-jokes": 1, "#p-avoid": 1}, 5, "profile fields on step 2")
        self.type_into("#p-name", "CI Tester")
        self.no_active_nav()
        self.shot("wizard-2-about-you")
        self.button("Next").click()
        self.wait(lambda: self.h1() == "Privacy", what="wizard step 3")
        self.expect({"#pv-apps": 1, "#pv-titles": 1, "#pv-doms": 1, "#pv-work": 1, "#pv-int": 1}, 5, "privacy fields on step 3")
        self.no_active_nav()
        self.shot("wizard-3-privacy")
        self.button("Next").click()  # saves the settings
        self.wait(lambda: self.h1() == "Start recording", 30, "wizard step 4")
        b = self.button("Start recording", timeout=30)  # after the recorder status check
        assert b.is_displayed() and b.is_enabled(), "Start recording is not usable"
        self.expect({".savebar button.primary": 1}, 2, "Finish button")
        self.no_active_nav()
        self.shot("wizard-4-start-recording")
        self.button("Finish").click()
        self.wait(lambda: self.h1() == "Health check", 30, "Health after the wizard")
        toml = DATA / "pipestory.toml"
        assert toml.exists(), f"the wizard did not write {toml}"

    def settings(self) -> None:
        self.click(self.button("Settings", "//nav"))
        self.wait(lambda: self.h1() == "Settings", what="Settings page")
        self.expect({"label.choice": 4, "#p-name": 1, "#d-start": 1, "#d-tz": 1, "#d-voice": 1, "#pv-doms": 1, "#f-data": 1, ".savebar button[type=submit]": 1}, 30, "Settings fields")
        self.shot("settings-loaded")
        bad = {
            "#d-tz": "Mars/Olympus",
            "#f-stories": "relative\\folder",
            "#pv-doms": "not a domain!!",
            "#p-name": "x" * 205,
        }
        for sel, v in bad.items():
            self.type_into(sel, v)
        self.click(self.button("Save settings"))
        want = ["err-timezone", "err-stories_dir", "err-denylist_domains", "err-profile.name"]
        self.wait(lambda: all(self.d.find_elements(By.ID, i) for i in want), 30, "inline errors for 4 fields")
        msgs = {i: self.d.find_element(By.ID, i).text for i in want}
        assert all(msgs.values()), f"empty inline error: {msgs}"
        status = self.text('.savebar [role="status"]')
        assert "need a fix" in status, f"unexpected save status {status!r}"
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", self.d.find_element(By.ID, "err-timezone"))
        self.shot("settings-invalid-values")
        before = (DATA / "pipestory.toml").read_bytes()
        assert b"Mars/Olympus" not in before, "invalid values were written"
        good = {"#d-tz": "+07:00", "#f-stories": "", "#pv-doms": "mybank.example", "#p-name": "CI Tester"}
        for sel, v in good.items():
            self.type_into(sel, v)
        self.click(self.button("Save settings"))
        self.wait(lambda: "Saved." in self.text('.savebar [role="status"]'), 30, "Saved.")
        assert not self.css(".field-error"), "field errors remain after valid values"
        self.shot("settings-saved")
        raw = (DATA / "pipestory.toml").read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), "pipestory.toml has a UTF-8 BOM"
        assert not raw.startswith((b"\xff\xfe", b"\xfe\xff")), "pipestory.toml is UTF-16"
        text = raw.decode("utf-8")  # strict: must be valid UTF-8
        assert re.search(r'^timezone = "\+07:00"', text, re.M), "timezone not saved"
        assert "mybank.example" in text and 'name = "CI Tester"' in text, "values not saved"
        print("  pipestory.toml: UTF-8 without BOM, values saved")

    def use_fake_llm(self) -> None:
        """The UI offers no `fake` provider; CI must never call a real LLM."""
        p = DATA / "pipestory.toml"
        text = p.read_text(encoding="utf-8")
        text = re.sub(r"(?ms)^\[llm\]\n.*?(?=^\[|\Z)", '[llm]\nprovider = "fake"\nfake_mode = "echo"\n\n', text)
        text = re.sub(r"(?m)^toast = true$", "toast = false", text)
        p.write_bytes(text.encode("utf-8"))
        assert 'provider = "fake"' in p.read_text(encoding="utf-8")

    def health(self) -> dict:
        self.click(self.button("Health", "//nav"))
        self.wait(lambda: self.h1() == "Health check", what="Health page")
        self.wait(lambda: len(self.css("ul.checks li.check")) >= 6 and "checking" not in self.text("ul.checks"), 60, "health checks")
        states = {}
        for li in self.css("ul.checks li.check"):
            label = li.find_element(By.TAG_NAME, "b").text.strip()
            cls = li.get_attribute("class").split()
            states[label] = next((c for c in cls if c in ("ok", "warn", "fail")), "?")
        return states

    def health_and_collector(self) -> None:
        st = self.health()
        print(f"  health: {st}")
        assert st.get("Collector") == "fail", f"collector should not run yet: {st}"
        assert st.get("Settings file") == "ok", st
        assert st.get("Storyteller (LLM)") == "ok", f"the fake storyteller should be ok: {st}"
        assert "Today's activity" in st and "Chrome history" in st and "Last episode build" in st, st
        self.expect({"ul.checks li.check": 6, "ul.checks li.check p": 6}, 5, "health check details")
        self.button("Build today's episode")
        self.shot("health-initial")
        self.click(self.button("Start", "//ul[@class='checks']"))
        self.button("Stop", "//ul[@class='checks']", 30)
        assert "Running" in self.css("ul.checks li.check")[0].text, self.css("ul.checks li.check")[0].text
        self.shot("collector-running")
        print("  collector running; recording 30 s")
        time.sleep(30)
        self.click(self.button("Stop", "//ul[@class='checks']"))
        self.button("Start", "//ul[@class='checks']", 30)
        self.click(self.button("Check again"))
        self.wait(lambda: self.button("Check again").is_enabled(), 60, "health refresh")
        st = self.health()
        print(f"  health after recording: {st}")
        assert st.get("Today's activity") in ("ok", "warn"), f"nothing recorded in 30 s: {st}"
        assert st.get("Collector") == "fail" and "Not running" in self.css("ul.checks li.check")[0].text, st
        self.shot("collector-stopped")

    def add_simulated_morning(self, exe: str) -> None:
        """30 s of collector data is a quiet day with no acts. Add a simulated
        workday (same +07:00 zone) to today's spool so the episode has acts."""
        h = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        today = h["today"]
        sim_home = Path(os.environ.get("RUNNER_TEMP", str(Path.home()))) / "pipestory-sim"
        env = dict(os.environ, PIPESTORY_HOME=str(sim_home))
        subprocess.run([exe, "simulate", "--scenario", "normal-workday", "--date", today], env=env, check=True)
        lines = (sim_home / "spool" / f"{today}.jsonl").read_text(encoding="utf-8")
        spool = DATA / "spool" / f"{today}.jsonl"
        spool.parent.mkdir(parents=True, exist_ok=True)
        with spool.open("a", encoding="utf-8", newline="\n") as f:
            f.write(lines)
        print(f"  added {len(lines.splitlines())} simulated segments to {spool.name}")

    def check_episode(self, voice: str) -> None:
        self.expect({'[data-testid="episode"] h1': 1, "p.dek": 1, "section.coldopen p": 1, "section.story article.chapter": 1, ".persona button": 3}, 30, f"{voice} episode")
        title = self.shown('[data-testid="episode"] h1')[0].text.strip()
        hook = self.text("section.coldopen")
        acts = self.shown("section.story article.chapter")
        pressed = [b.text for b in self.css(".persona button") if b.get_attribute("aria-pressed") == "true"]
        print(f"  {voice}: {title!r}, hook {len(hook)} chars, {len(acts)} act(s)")
        assert title and len(hook) > 20 and acts, "episode view is missing the title, the hook or acts"
        assert pressed == [voice.capitalize()], f"voice buttons pressed: {pressed}"

    def build_episode(self) -> None:
        self.health()
        self.click(self.button("Build today's episode"))
        self.wait(lambda: "working" in self.text(".job") or "done" in self.text(".job") or self.css('[data-testid="episode"]'), 30, "build started")
        if self.shown(".job"):
            self.expect({".job pre.log": 1}, 5, "build log")
            self.shot("build-running")
        self.wait(lambda: ("done" in self.text(".job p") or "did not finish" in self.text(".job p")) or self.css('[data-testid="episode"]'), 300, "build finished")
        assert not self.css(".job .notice.err"), f"build failed: {self.text('.job')}"
        self.one('[data-testid="episode"]', 60)
        self.check_episode("roast")
        self.shot("episode-view")
        self.click(self.button("Coach", "//div[@class='persona']"))
        self.wait(lambda: self.button("Coach", "//div[@class='persona']").get_attribute("aria-pressed") == "true", 120, "coach voice")
        assert not self.css('[data-testid="episode"] .notice.err'), self.text('[data-testid="episode"] .notice')
        self.d.execute_script("window.scrollTo(0, 0)")
        self.check_episode("coach")
        self.shot("episode-voice-coach")

    def data_folder_button(self) -> None:
        self.click(self.button("Settings", "//nav"))
        b = self.button("Open data folder", timeout=30)
        assert b.is_displayed() and b.is_enabled()
        path = self.one("#f-data").get_attribute("value")
        assert path and path.lower().rstrip("\\").endswith("pipestory"), f"data folder field shows {path!r}"
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", b)
        self.shot("settings-open-data-folder")

    def phone_companion(self) -> None:
        """Settings -> Phone companion: off by default; on starts the LAN sync service in
        the app and shows a one-time pairing code whose certificate pin matches the
        service's TLS certificate; off stops it (docs/ANDROID_COMPANION.md)."""
        import hashlib  # noqa: PLC0415
        import socket  # noqa: PLC0415
        import ssl  # noqa: PLC0415
        from urllib.parse import parse_qs  # noqa: PLC0415

        box = self.d.find_element(By.XPATH, "//fieldset[@aria-label='Phone companion']//input[@type='checkbox']")
        assert not box.is_selected(), "Phone companion must be off by default"
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", box)
        self.click(box)
        self.wait(lambda: "pipestory-pair:v1?h=" in self.text("code.paircode"), 30, "a pairing code")
        code = self.text("code.paircode").strip()
        q = {k: v[0] for k, v in parse_qs(code.split("?", 1)[1]).items()}
        assert self.css(".qr svg"), "no QR code"
        assert (DATA / "sync" / "cert.der").exists(), "no certificate in sync/"
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the pin is the trust, as on the phone
        with socket.create_connection((q["h"], int(q["p"])), timeout=10) as raw, ctx.wrap_socket(raw) as tls:
            fp = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest().upper()
        assert fp == q["f"], f"certificate {fp} does not match the pin {q['f']}"
        print(f"  phone companion on {q['h']}:{q['p']}, TLS certificate matches the pin")
        self.d.execute_script("document.querySelector('.pairing').scrollIntoView({block: 'center'});")
        self.shot("settings-phone-companion")
        self.click(self.d.find_element(By.XPATH, "//fieldset[@aria-label='Phone companion']//input[@type='checkbox']"))
        self.wait(lambda: not self.css("code.paircode"), 30, "the pairing code gone")
        state = json.loads((DATA / "sync" / "state.json").read_text(encoding="utf-8"))
        assert state.get("enabled") is False, state
        log = (DATA / "logs" / "sync.log").read_text(encoding="utf-8")
        assert "service started" in log and "service stopped" in log, log

    def close(self) -> None:
        try:
            self.d.quit()
        except WebDriverException:
            pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default=r"C:\Program Files\PipeStory\pipestory-app.exe")
    ap.add_argument("--cli", default=r"C:\Program Files\PipeStory\pipestory.exe")
    ap.add_argument("--out", default="ui-screenshots")
    ap.add_argument("--driver-url", default="http://127.0.0.1:4444")
    ap.add_argument("--attach-port", type=int, default=0, help="start the app with this WebView2 debugging port and attach (no tauri-driver)")
    ap.add_argument("--edgedriver", default=os.environ.get("EDGEDRIVER", ""))
    a = ap.parse_args()
    out = Path(a.out)
    t = UiTest(a.app, out, a.driver_url, a.edgedriver, a.attach_port)
    failure = None
    try:
        t.wizard()
        t.settings()
        t.use_fake_llm()
        t.health_and_collector()
        t.add_simulated_morning(a.cli)
        t.build_episode()
        t.data_folder_button()
        t.phone_companion()
    except Exception as e:  # noqa: BLE001 - reported below, with a screenshot
        failure = f"{type(e).__name__}: {e}"
        traceback.print_exc()
        try:
            t.shot("FAILED")
        except Exception:  # noqa: BLE001
            pass
    finally:
        t.collect_errors("end")
        t.close()
    (out / "console-errors.json").write_text(json.dumps(t.errors, indent=1), encoding="utf-8")
    (out / "steps.json").write_text(json.dumps({"steps": t.steps, "failure": failure}, indent=1), encoding="utf-8")
    if t.errors:
        print(f"{len(t.errors)} console error(s):")
        for e in t.errors:
            print(f"  [{e['step']}] {e['error']}")
    if failure:
        print(f"UI test FAILED: {failure}")
        return 1
    if t.errors:
        print("UI test FAILED: the app logged console errors")
        return 1
    print(f"UI test passed: {len(t.steps)} steps, screenshots in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
