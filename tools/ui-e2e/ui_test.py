"""Short smoke test of the INSTALLED PipeStory app on Windows (CI: windows-latest).

It checks only that the shipped app works at all: launches, first-run wizard to Home,
health ok, one episode built with the fake LLM and rendered, a second launch reaches the
running app (single instance, tray hide/show), and the app closes cleanly. Screens, copy,
settings, pause, voice notes, languages, ... are covered by pytest, vitest and the web UI
e2e (app/e2e), which run on every screen in EN + ID on desktop and phone sizes. Keep this
file SHORT: every extra step here is a new way to fail on Windows for no product reason.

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
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.options import ArgOptions
from selenium.webdriver.support.ui import WebDriverWait

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "PipeStory"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUMID_KEY = r"Software\Classes\AppUserModelId\app.pipestory.desktop"
TASK = "PipeStory Morning"


def reg_value(key: str, name: str):
    """HKCU value or None (Windows only)."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def task_xml() -> str | None:
    r = subprocess.run(["schtasks", "/Query", "/TN", TASK, "/XML"], capture_output=True)
    if r.returncode != 0:
        return None
    raw = r.stdout
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in raw[:200]:
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8", "replace")


def app_processes() -> list[int]:
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq pipestory-app.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True)
    return [int(line.split('","')[1]) for line in r.stdout.splitlines() if line.startswith('"pipestory-app.exe"')]


def main_window(pid: int, visible_only: bool = True) -> int | None:
    """The top-level window titled PipeStory owned by `pid` (visible only, by default)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == "PipeStory" and (user32.IsWindowVisible(hwnd) or not visible_only):
                found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def main_window_visible(pid: int) -> bool:
    return main_window(pid) is not None


def close_window(hwnd: int) -> None:
    """What the title bar's X does: WM_CLOSE."""
    import ctypes

    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)


class UiTest:
    def __init__(self, app: str, out: Path, driver_url: str, edgedriver: str = "", port: int = 0, fake_mic: str = ""):
        self.fake_mic = fake_mic
        self.collector_exe = str(Path(app).with_name("pipestory-collector.exe"))
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.n = 0
        self.errors: list[dict] = []
        self.steps: list[dict] = []
        self.proc = None
        self.app, self.edgedriver, self.port = app, edgedriver, port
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

        args = f"--remote-debugging-port={port}"
        if self.fake_mic:
            # M4: a fake microphone that plays a speech recording, no permission prompt
            args += f' --use-fake-device-for-media-stream --use-fake-ui-for-media-stream --use-file-for-fake-audio-capture="{self.fake_mic}"'
        env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=args)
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
        xp = f"{scope}//button[normalize-space()={json.dumps(text, ensure_ascii=False)}]"  # no \\u escapes in XPath
        return self.wait(lambda: next((b for b in self.d.find_elements(By.XPATH, xp) if b.is_displayed()), None), timeout, f"button '{text}'")

    def click(self, el) -> None:
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
        try:
            el.click()
        except WebDriverException:
            # 0.9 switches: the checkbox is transparent over its track
            self.d.execute_script("arguments[0].click()", el)

    # ---------------------------------------------------------- 0.9 shell --
    def open_drawer(self) -> None:
        """Narrow windows (the CI runner's) show the sidebar as a drawer behind ☰."""
        if not self.one('.side [data-nav="home"]').is_displayed():
            self.click(self.one('[data-action="menu"]'))
            self.wait(lambda: self.one('.side [data-nav="home"]').is_displayed(), 10, "the drawer")

    def nav(self, key: str) -> None:
        """Sidebar: home, library, lookback, stats, notes, settings, health."""
        self.open_drawer()
        self.click(self.one(f'.side [data-nav="{key}"]'))

    def text(self, sel: str) -> str:
        # a page that re-renders (a mode page reloading) replaces its elements: read again
        for _ in range(5):
            try:
                return " ".join(e.text for e in self.css(sel))
            except StaleElementReferenceException:
                time.sleep(0.3)
        return ""

    def h1(self) -> str:
        # the episode view re-mounts on navigation: retry a stale element
        for _ in range(5):
            try:
                return self.one("h1").text.strip()
            except StaleElementReferenceException:
                time.sleep(0.2)
        return ""

    def shown(self, sel: str) -> list:
        return [e for e in self.css(sel) if e.is_displayed()]

    def expect(self, checks: dict, timeout=5, what="content") -> None:
        """{css selector: minimum number of VISIBLE elements}; fails with what is missing."""
        try:
            self.wait(lambda: all(len(self.shown(k)) >= n for k, n in checks.items()), timeout, what)
        except AssertionError:
            have = {k: len(self.shown(k)) for k in checks}
            raise AssertionError(f"{what}: expected at least {checks}, visible {have}") from None

    def wizard(self) -> None:
        """First run: pick "No LLM" and click through to the end (Health)."""
        self.one('section[aria-label="First-time setup"]', 60)
        self.wait(lambda: self.h1() == "Storyteller", 60, "wizard step 1")
        self.click(self.wait(lambda: (self.d.find_elements(By.XPATH, "//label[.//input[@name='provider' and @value='none']]") or [None])[0], 30, "No LLM choice"))
        self.shot("wizard-1")
        for title in ("About you", "Privacy", "Start recording"):
            self.button("Next", timeout=30).click()
            self.wait(lambda: self.h1() == title, 60, f"wizard step '{title}'")
        self.button("Finish", timeout=30).click()
        self.wait(lambda: self.h1() == "Health check", 60, "Health after the wizard")
        assert (DATA / "pipestory.toml").exists(), "the wizard did not write pipestory.toml"

    def use_fake_llm(self) -> None:
        """The UI offers no `fake` provider; CI must never call a real LLM."""
        p = DATA / "pipestory.toml"
        text = p.read_text(encoding="utf-8")
        text = re.sub(r"(?ms)^\[llm\]\n.*?(?=^\[|\Z)", '[llm]\nprovider = "fake"\nfake_mode = "echo"\n\n', text)
        text = re.sub(r"(?m)^toast = true$", "toast = false", text)
        p.write_bytes(text.encode("utf-8"))
        assert 'provider = "fake"' in p.read_text(encoding="utf-8")

    def health(self) -> dict:
        self.nav("health")
        self.wait(lambda: self.h1() == "Health check", what="Health page")
        self.wait(lambda: len(self.css("ul.checks li.check")) >= 6 and "checking" not in self.text("ul.checks"), 90, "health checks")
        states = {}
        for li in self.css("ul.checks li.check"):
            label = li.find_element(By.TAG_NAME, "b").text.strip()
            cls = li.get_attribute("class").split()
            states[label] = next((c for c in cls if c in ("ok", "warn", "fail")), "?")
        return states

    def health_ok(self) -> None:
        st = self.health()
        print(f"  health: {st}")
        assert st.get("Settings file") == "ok", st
        assert st.get("Storyteller (LLM)") == "ok", f"the fake storyteller should be ok: {st}"
        self.shot("health")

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

    def build_episode(self) -> None:
        self.health()
        self.click(self.button("Build today's episode"))
        self.wait(lambda: ("done" in self.text(".job p") or "did not finish" in self.text(".job p")) or self.css('[data-testid="episode"]'), 300, "build finished")
        assert not self.css(".job .notice.err"), f"build failed: {self.text('.job')}"
        self.one('[data-testid="episode"]', 120)
        self.expect({'[data-testid="episode"] h1': 1, "section.story article.chapter": 1}, 60, "the episode (title and an act)")
        assert self.shown('[data-testid="episode"] h1')[0].text.strip(), "the episode has no title"
        self.shot("episode")

    def single_instance_and_tray(self, app: str) -> None:
        """A second launch reaches the running app; closing the window hides it to the tray."""
        pid = app_processes()
        assert len(pid) == 1, f"expected one app process, got {pid}"
        pid = pid[0]
        self.wait(lambda: main_window_visible(pid), 30, "the main window")
        close_window(main_window(pid))
        self.wait(lambda: not main_window_visible(pid), 30, "the window to hide")
        assert app_processes() == [pid], "closing the window quit the app"
        subprocess.run([app], timeout=120)
        self.wait(lambda: main_window_visible(pid), 30, "the window to come back on a second launch")
        assert app_processes() == [pid], f"a second app instance stayed: {app_processes()}"

    def close(self) -> None:
        try:
            self.d.quit()
        except WebDriverException:
            pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()




def main() -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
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
        t.use_fake_llm()
        t.health_ok()
        t.add_simulated_morning(a.cli)
        t.build_episode()
        t.single_instance_and_tray(a.app)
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
        print(f"UI smoke FAILED: {failure}")
        return 1
    if t.errors:
        print("UI smoke FAILED: the app logged console errors")
        return 1
    print(f"UI smoke passed: {len(t.steps)} steps, screenshots in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
