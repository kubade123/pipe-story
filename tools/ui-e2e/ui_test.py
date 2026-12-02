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

import base64
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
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

    def settings_tab(self, tab: str) -> None:
        if self.h1() not in ("Settings", "Pengaturan"):
            self.nav("settings")
            self.wait(lambda: self.h1() in ("Settings", "Pengaturan"), what="Settings page")
        self.click(self.one(f'[data-stab="{tab}"]'))
        self.wait(lambda: self.one(f'[data-stab="{tab}"]').get_attribute("aria-selected") == "true", 10, f"the {tab} tab")

    def save_settings(self, expect_saved: bool = True) -> None:
        self.click(self.one('[data-action="save-settings"]'))
        if expect_saved:
            self.wait(lambda: "Saved." in self.text('.savebar [role="status"]') or "Tersimpan." in self.text('.savebar [role="status"]'), 30, "Saved.")

    def open_episode(self, date: str | None = None) -> None:
        """Home -> the feed row of `date` (default: the newest) -> the reader."""
        self.nav("home")
        sel = f'[data-testid="feed-card"][data-date="{date}"] .cbody' if date else '[data-testid="feed-card"] .cbody'
        self.click(self.one(sel, 60))
        # the reader; M7 keeps the tab the last day was read in (it may not be Story)
        self.one('[data-testid="reader"]', 30)
        self.wait(lambda: self.css('[data-testid="episode"] h1') or self.css('[data-testid="mode-tabs"]'), 30, "the day in the reader")

    def type_into(self, sel: str, text: str) -> None:
        el = self.one(sel)
        self.click(el)
        el.send_keys(Keys.CONTROL, "a")
        el.send_keys(Keys.DELETE)
        if text:
            el.send_keys(text)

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

    def eyebrow(self) -> str:
        """The episode's eyebrow, lower case (CSS shows it in capitals)."""
        try:
            return self.text('[data-testid="episode"] .hero .eyebrow').lower()
        except StaleElementReferenceException:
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

    def no_active_nav(self) -> None:
        assert not self.shown(".side"), "the wizard shows the sidebar"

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
        self.registered("after the wizard")

    def registered(self, when: str) -> None:
        """M3: the app applied [app]: autostart at logon (--background), the backup
        morning task and the toast sender name."""
        try:
            self.wait(lambda: reg_value(RUN_KEY, "PipeStory") and task_xml() and reg_value(AUMID_KEY, "DisplayName"), 30, f"autostart, task and toast registration {when}")
        except AssertionError:
            print(f"  Run={reg_value(RUN_KEY, 'PipeStory')!r} task={(task_xml() or '')[:120]!r} AUMID={reg_value(AUMID_KEY, 'DisplayName')!r}")
            raise
        run = reg_value(RUN_KEY, "PipeStory")
        assert "pipestory-app.exe" in run.lower() and "--background" in run, run
        assert reg_value(AUMID_KEY, "DisplayName") == "PipeStory"
        xml = task_xml()
        assert "--morning" in xml and "pipestory-app.exe" in xml.lower() and "<StartWhenAvailable>true" in xml, xml[:400]
        print(f"  registered {when}: Run = {run}; task '{TASK}' present; AUMID DisplayName = PipeStory")

    def settings(self) -> None:
        """0.9 Settings: 8 tabs, autosave, a problem list naming each field with its tab
        and jumping there (also into a side panel), Required labels."""
        self.nav("settings")
        self.wait(lambda: self.h1() == "Settings", what="Settings page")
        tabs = [b.get_attribute("data-stab") for b in self.css("[data-stab]")]
        assert tabs == ["profile", "storytellers", "privacy", "capture", "music", "phone", "ai", "app", "advanced"], tabs
        self.expect({"#p-name": 1, '[data-testid="required-note"]': 1}, 30, "Profile tab")
        self.shot("settings-loaded")
        self.settings_tab("ai")
        self.expect({"label.choice": 4}, 10, "storyteller choices in AI")
        self.shot("settings-ai")
        self.settings_tab("capture")
        self.expect({"#d-start": 1, "#d-tz": 1, '[data-required="day_start"]': 1}, 10, "Capture tab with Required labels")
        self.type_into("#d-tz", "Mars/Olympus")
        self.settings_tab("advanced")
        self.expect({"#f-data": 1, "#f-stories": 1}, 10, "Advanced tab")
        self.type_into("#f-stories", "relative\\folder")
        # 0.10.1: apps and sites are pickers that refuse a bad entry themselves; the
        # pipeline's own check still guards the typed list of internal host names
        self.settings_tab("privacy")
        self.click(self.one('details[data-sub="pv-int"] > summary'))
        self.type_into("#pv-int", "not a domain!!")
        self.click(self.one('details[data-sub="pv-int"] [data-action="sub-done"]'))
        self.settings_tab("profile")
        self.type_into("#p-name", "x" * 205)
        self.save_settings(expect_saved=False)
        want = ["err-timezone", "err-stories_dir", "err-internal_hostnames", "err-profile.name"]
        self.wait(lambda: all(self.d.find_elements(By.ID, i) for i in want), 30, "inline errors for 4 fields")
        # autosaves of the earlier changes may still be queued: wait for the last answer
        try:
            self.wait(lambda: "Fix 4 fields" in self.text('.savebar [role="status"]') and "Capture › Time zone" in self.text('[data-testid="save-errors"]'), 30, "the save status naming 4 fields")
        except AssertionError:
            raise AssertionError(f"unexpected save status {self.text('.savebar [role=status]')!r}; summary {self.text('[data-testid=save-errors]')!r}") from None
        summary = self.text('[data-testid="save-errors"]')
        assert all(x in summary for x in ("Capture › Time zone", "Profile › Name", "Privacy › Internal host names to mask", "Advanced › Markdown episodes folder")), summary
        # Save now jumped to the first problem; the tabs count theirs
        assert self.one("#p-name").get_attribute("aria-invalid") == "true", "the name field is not marked invalid"
        self.shot("settings-invalid-values")
        self.click(self.button("Time zone", "//div[@data-testid='save-errors']"))
        self.wait(lambda: self.one('[data-stab="capture"]').get_attribute("aria-selected") == "true" and self.d.execute_script("return document.activeElement.id") == "d-tz", 10, "the jump to Capture > Time zone")
        assert self.one("#d-tz").get_attribute("aria-invalid") == "true", "the time zone field is not marked invalid"
        self.shot("settings-jump-to-field")
        self.click(self.button("Internal host names to mask (company servers)", "//div[@data-testid='save-errors']"))
        self.wait(lambda: self.d.execute_script("return document.getElementById('pv-int').closest('details').open && document.activeElement.id === 'pv-int'"), 10, "the side panel opened on the field")
        self.shot("settings-jump-into-subpage")
        before = (DATA / "pipestory.toml").read_bytes()
        assert b"Mars/Olympus" not in before, "invalid values were written"
        self.type_into("#pv-int", "corp.example.local")
        self.click(self.one('details[data-sub="pv-int"] [data-action="sub-done"]'))
        for tab, sel, v in (("capture", "#d-tz", "+07:00"), ("advanced", "#f-stories", ""), ("profile", "#p-name", "CI Tester")):
            self.settings_tab(tab)
            self.type_into(sel, v)
        self.save_settings()
        assert not self.css(".field-error"), "field errors remain after valid values"
        self.shot("settings-saved")
        self.hidden_field_error()
        raw = (DATA / "pipestory.toml").read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), "pipestory.toml has a UTF-8 BOM"
        assert not raw.startswith((b"\xff\xfe", b"\xfe\xff")), "pipestory.toml is UTF-16"
        text = raw.decode("utf-8")  # strict: must be valid UTF-8
        assert re.search(r'^timezone = "\+07:00"', text, re.M), "timezone not saved"
        assert "corp.example.local" in text and 'name = "CI Tester"' in text, "values not saved"
        print("  pipestory.toml: UTF-8 without BOM, values saved")
        # autosave: a toggle saves by itself
        self.settings_tab("app")
        toast = self.one("#a-toast")
        was = toast.is_selected()
        self.click(toast)
        self.wait(lambda: ("toast = false" if was else "toast = true") in (DATA / "pipestory.toml").read_text(encoding="utf-8"), 30, "the toggle saved by itself")
        self.click(self.one("#a-toast"))
        self.wait(lambda: ("toast = true" if was else "toast = false") in (DATA / "pipestory.toml").read_text(encoding="utf-8"), 30, "the toggle saved back")
        print("  autosave: a toggle is written without pressing anything")

    def toml_list(self, key: str, table: str = "") -> list[str]:
        import tomllib

        d = tomllib.loads((DATA / "pipestory.toml").read_text(encoding="utf-8"))
        return list((d.get(table) or {}).get(key, []) if table else d.get(key, []))

    def pick(self, sub: str, box: str, query: str, key: str, timeout: int = 120):
        """Open a picker's side panel, search, click the result whose exe/domain is `key`
        (any case); returns the option's key as the app shows it."""
        if not self.d.execute_script(f"return document.querySelector('details[data-sub=\"{sub}\"]').open"):
            self.click(self.one(f'details[data-sub="{sub}"] > summary'))
        self.type_into(f"#{box}", query)
        opt = self.one(f'#{box}-list [data-key="{key}" i]', timeout)  # the sources come from pipestory.exe
        got = opt.get_attribute("data-key")
        self.click(opt)
        self.wait(lambda: self.css(f'#{box}-list [data-key="{key}" i][aria-selected="true"]') and self.css(f'[data-testid="picker-{box}"] [data-chip="{got}"]'), 10, f"the {got} chip")
        return got

    def custom(self, box: str, text: str) -> None:
        el = self.one(f"#{box}")
        self.type_into(f"#{box}", text)
        self.wait(lambda: self.css(f"#{box}-list [data-custom]"), 10, f"Add custom: {text}")
        el.send_keys(Keys.ENTER)
        self.wait(lambda: self.css(f'[data-testid="picker-{box}"] [data-chip="{text}"]'), 10, f"the {text} chip")

    def pickers(self) -> None:
        """0.10.1: apps and websites are chosen from searchable lists (pipestory pick
        sources: programs installed on this PC, apps used, Chrome sites), not typed.
        Search "chr", pick Chrome, the chip appears, saved to pipestory.toml; a custom
        wildcard app and site; Chrome removed again (later steps record Chrome)."""
        self.settings_tab("privacy")
        self.click(self.one('details[data-sub="pv-apps"] > summary'))
        self.wait(lambda: self.css("#pv-apps-list [data-key]"), 120, "the app list (installed programs)")
        n = len(self.css("#pv-apps-list [data-key]"))
        print(f"  picker: {n} apps to choose from, {len(self.css('#pv-apps-list img.av'))} with an icon")
        self.type_into("#pv-apps", "chr")
        self.one('#pv-apps-list [data-key="chrome.exe" i]', 30)
        names = self.text('#pv-apps-list [data-key="chrome.exe" i] .nm b')
        assert "chrome" in names.lower(), names
        self.shot("settings-picker-search-chr")
        chrome = self.pick("pv-apps", "pv-apps", "chr", "chrome.exe")
        self.custom("pv-apps", "KeePass*.exe")
        assert "pattern" in self.text('[data-testid="picker-pv-apps"] [data-chip="KeePass*.exe"]').lower()
        # Esc with a search typed clears it and keeps the panel (with an empty box Esc closes it)
        self.type_into("#pv-apps", "zo")
        self.d.find_element(By.ID, "pv-apps").send_keys(Keys.ESCAPE)
        self.wait(lambda: self.one("#pv-apps").get_attribute("value") == "", 5, "Esc cleared the search")
        assert self.d.execute_script("return document.querySelector('details[data-sub=\"pv-apps\"]').open"), "Esc closed the panel"
        self.shot("settings-picker-chosen")
        self.click(self.one('details[data-sub="pv-apps"] [data-action="sub-done"]'))
        self.wait(lambda: {chrome.lower(), "keepass*.exe"} <= {x.lower() for x in self.toml_list("denylist_apps")}, 30, "denylist_apps written to pipestory.toml")
        print(f"  pipestory.toml: denylist_apps = {self.toml_list('denylist_apps')}")
        # a website: a custom wildcard (the pipeline's domain rule)
        self.click(self.one('details[data-sub="pv-doms"] > summary'))
        self.custom("pv-doms", "*.bank.example")
        self.shot("settings-picker-sites")
        self.click(self.one('details[data-sub="pv-doms"] [data-action="sub-done"]'))
        self.wait(lambda: "*.bank.example" in self.toml_list("denylist_domains"), 30, "denylist_domains written")
        # Chrome off the list again: the rest of the test records Chrome
        self.click(self.one('details[data-sub="pv-apps"] > summary'))
        self.click(self.one(f'[data-testid="picker-pv-apps"] [data-chip="{chrome}"] button'))
        self.click(self.one('details[data-sub="pv-apps"] [data-action="sub-done"]'))
        self.wait(lambda: chrome.lower() not in {x.lower() for x in self.toml_list("denylist_apps")}, 30, "Chrome removed from denylist_apps")
        # never-screenshot apps: the same picker, PC apps only
        self.settings_tab("capture")
        self.click(self.one('details[data-sub="shots-never"] > summary'))
        self.custom("s-apps", "Fiddle*.exe")
        assert not self.css('#s-apps-list [data-key^="com." i]'), "phone apps in the screenshot list"
        self.click(self.one('details[data-sub="shots-never"] [data-action="sub-done"]'))
        self.wait(lambda: "Fiddle*.exe" in self.toml_list("exclude_apps", "screenshots"), 30, "screenshots.exclude_apps written")

    def restart_app(self) -> None:
        """Quit the app (and its recorder) and start it again, attached as before."""
        assert self.port, "restarting needs --attach-port"
        try:
            self.d.quit()
        except WebDriverException:
            pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        for exe in ("pipestory-app.exe", "pipestory-collector.exe"):
            subprocess.run(["taskkill", "/F", "/IM", exe], capture_output=True)
        deadline = time.time() + 30
        while app_processes() and time.time() < deadline:
            time.sleep(0.5)
        self.d = self.attach(self.app, self.edgedriver, self.port)
        self.d.implicitly_wait(0)

    def claude_has_no_ollama_address(self) -> None:
        """0.10.1, owner's bug: "http://localhost:11434 always comes back after I chose
        Claude". Choose Claude (Anthropic API), save, restart the app, reopen Settings › AI:
        no address shown, and pipestory.toml keeps Ollama's address only under [llm.ollama].
        Screenshots in English and Indonesian."""
        import tomllib

        self.settings_tab("ai")
        self.click(self.d.find_element(By.XPATH, "//label[.//input[@name='provider' and @value='anthropic']]"))
        self.one("#llm-claude", 10)
        assert self.one("#llm-url").get_attribute("value") == "", "an address is filled in for Claude"
        assert not self.one("#llm-url").is_displayed(), "the custom endpoint should start closed"
        self.save_settings()
        # "Saved." may still be the previous save's: wait for the file itself
        read = lambda: tomllib.loads((DATA / "pipestory.toml").read_text(encoding="utf-8"))["llm"]  # noqa: E731
        self.wait(lambda: read().get("provider") == "anthropic", 30, "provider = anthropic in pipestory.toml")
        llm = read()
        assert "base_url" not in llm and "base_url" not in llm.get("anthropic", {}), f"an address saved for Claude: {llm}"
        assert "localhost:11434" not in str(llm.get("anthropic", {})), llm
        print(f"  pipestory.toml [llm]: provider = anthropic, [llm.anthropic] = {llm.get('anthropic')}, [llm.ollama] = {llm.get('ollama')}")
        self.restart_app()
        # any page with its heading (the empty home has one too since 0.11.2; it used to pass
        # only while the slow one-file pipeline kept the home page loading)
        self.wait(lambda: self.css("h1") or self.css('[data-testid="no-episodes"]'), 60, "the app after the restart")
        self.settings_tab("ai")
        self.one("#llm-claude", 30)
        self.wait(lambda: self.one('input[name="provider"][value="anthropic"]').is_selected(), 10, "Claude still chosen after the restart")
        ai = self.text('[data-tab="ai"]')
        assert "localhost:11434" not in ai, f"the Ollama address came back: {ai[:300]}"
        assert self.one("#llm-url").get_attribute("value") == "" and not self.one("#llm-url").is_displayed()
        self.d.execute_script("document.getElementById('llm-provider').scrollIntoView({block: 'start'})")
        self.shot("settings-ai-claude-after-restart")
        # the same page in Indonesian
        self.settings_tab("app")
        lang = self.one("#l-app").get_attribute("value")
        self.d.execute_script("const s = document.getElementById('l-app'); s.value = 'id'; s.dispatchEvent(new Event('change', {bubbles: true}));")
        self.wait(lambda: self.h1() == "Pengaturan", 30, "Settings in Indonesian")
        self.settings_tab("ai")
        ai = self.text('[data-tab="ai"]')
        assert "localhost:11434" not in ai and "Endpoint khusus" in ai, ai[:300]
        self.d.execute_script("document.getElementById('llm-provider').scrollIntoView({block: 'start'})")
        self.shot("id-settings-ai-claude")
        self.settings_tab("app")
        self.d.execute_script(f"const s = document.getElementById('l-app'); s.value = {json.dumps(lang)}; s.dispatchEvent(new Event('change', {{bubbles: true}}));")
        self.wait(lambda: self.h1() == "Settings", 30, "Settings back in English")
        # back to No LLM for the next steps (they switch to the fake storyteller)
        self.settings_tab("ai")
        self.click(self.d.find_element(By.XPATH, "//label[.//input[@name='provider' and @value='none']]"))
        self.save_settings()
        self.wait(lambda: read().get("provider") == "none", 30, "provider = none in pipestory.toml")

    def hidden_field_error(self) -> None:
        """0.7 (owner's bug: "fields marked in red" but none visible): an invalid value in a
        collapsed section is named in the summary; its link opens the section and focuses
        the field, which is marked invalid. Then back to "No LLM" and saved."""
        self.settings_tab("ai")

        def choose_router():
            if not self.css('input[name="provider"][value="openai_compatible"]:checked'):
                self.click(self.d.find_element(By.XPATH, "//label[.//input[@name='provider' and @value='openai_compatible']]"))
            return self.shown("#llm-url") and self.shown("#llm-model")

        # Settings may still be reloading after "Saved." (it re-renders the form): choose
        # the router and type again until the values stick
        for attempt in range(4):
            try:
                self.wait(choose_router, 30, "9router chosen")
                self.type_into("#llm-model", "mock-model")
                time.sleep(1)
                if self.shown("#llm-model") and self.one("#llm-model").get_attribute("value") == "mock-model":
                    break
            except (StaleElementReferenceException, AssertionError):
                if attempt == 3:
                    raise
                time.sleep(2)
        self.d.execute_script("const e = document.getElementById('llm-env'); e.closest('details').open = false; e.value = 'NOT VALID!'; e.dispatchEvent(new Event('input', {bubbles: true}));")
        assert not self.d.execute_script("return document.getElementById('llm-env').closest('details').open"), "the section should start closed"
        self.save_settings(expect_saved=False)
        self.wait(lambda: "Environment variable name" in self.text('[data-testid="save-errors"]'), 30, "the summary naming the hidden field")
        self.click(self.button("Environment variable name", "//div[@data-testid='save-errors']"))
        self.wait(lambda: self.d.execute_script("return document.getElementById('llm-env').closest('details').open && document.activeElement.id === 'llm-env'"), 10, "the field revealed and focused")
        assert self.one("#llm-env").get_attribute("aria-invalid") == "true", "the hidden field is not marked invalid"
        assert self.css("#err-llm\\.api_key_env") or self.d.find_elements(By.ID, "err-llm.api_key_env"), "no message next to the field"
        self.shot("settings-hidden-field-error")
        self.click(self.d.find_element(By.XPATH, "//label[.//input[@name='provider' and @value='none']]"))
        self.save_settings()
        assert not self.css('[data-testid="save-errors"]')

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
        # M3: the app restarts a collector that dies (here: killed)
        subprocess.run(["taskkill", "/F", "/IM", "pipestory-collector.exe"], capture_output=True)
        print("  collector killed; waiting for the supervisor")
        self.wait(lambda: subprocess.run([self.collector_exe, "status"], capture_output=True).returncode == 0, 45, "the supervisor to restart the collector")
        self.click(self.button("Check again"))
        self.wait(lambda: "Restarted 1 time" in self.text('[data-testid="restarts"]'), 30, "restart count in Health")
        assert "Running" in self.css("ul.checks li.check")[0].text
        self.shot("collector-restarted")
        # M3 + 0.16: pause and resume (the tray uses the same commands). Health asks what to pause:
        # PC + phone (default), PC only, phone only.
        tracking = '[data-testid="tracking"]'
        self.expect({f'{tracking} [role="radio"]': 3}, 5, "the three pause choices")
        assert self.css(f'{tracking} [role="radio"][aria-checked="true"]')[0].get_attribute("data-scope") == "both", "PC + phone is the default"
        # PC only: this PC stops, the phone keeps recording
        self.click(self.button("PC only"))
        self.click(self.button("Pause 15 min"))
        self.wait(lambda: "PC paused until" in self.text(tracking), 15, "PC paused state")
        assert "phone paused" not in self.text(tracking).lower(), self.text(tracking)
        until = (DATA / "pause_until").read_text(encoding="utf-8").strip()
        assert until[:4].isdigit() and "T" in until, f"pause_until = {until!r}"
        self.shot("tracking-paused-pc-only")
        self.click(self.button("Resume tracking"))
        self.wait(lambda: not (DATA / "pause_until").exists(), 10, "pause file removed (PC only)")
        self.button("Pause until resumed", timeout=10)
        # PC + phone: both sides paused (no phone is paired in this test, which Health says), one Resume button
        self.click(self.button("PC + phone"))
        self.click(self.button("Pause 15 min"))
        self.wait(lambda: "PC paused until" in self.text(tracking) and "phone paused until" in self.text(tracking), 15, "PC + phone paused state")
        assert "No phone is paired" in self.text(tracking), self.text(tracking)
        until = (DATA / "pause_until").read_text(encoding="utf-8").strip()
        assert until[:4].isdigit() and "T" in until, f"pause_until = {until!r}"
        self.expect({f"{tracking} button": 1}, 5, "Resume button (the choices hide while both sides are paused)")
        self.shot("tracking-paused")
        self.click(self.button("Resume tracking"))
        self.wait(lambda: not (DATA / "pause_until").exists(), 10, "pause file removed")
        self.button("Pause until resumed", timeout=10)
        print(f"  paused until {until}, resumed")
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
        byline = self.text(".byline")
        assert ("fake-1" in byline or "PipeStory template" in byline) and "llama" not in byline, f"byline names the wrong writer: {byline!r}"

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
        self.journal_motion()
        self.click(self.button("Coach", "//div[@class='persona']"))
        self.wait(lambda: self.button("Coach", "//div[@class='persona']").get_attribute("aria-pressed") == "true", 120, "coach voice")
        assert not self.css('[data-testid="episode"] .notice.err'), self.text('[data-testid="episode"] .notice')
        self.d.execute_script("window.scrollTo(0, 0)")
        self.check_episode("coach")
        self.shot("episode-voice-coach")

    def motion(self, value: str) -> None:
        """Emulate prefers-reduced-motion (`reduce` / `no-preference`) and reload:
        CI runners report `reduce`, so both paths are tested on purpose."""
        self.d.execute_cdp_cmd("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": value}]})
        self.d.execute_script("location.reload()")
        time.sleep(1)
        self.open_episode()  # 0.9: the app starts on Home; open the newest episode again
        self.expect({'[data-testid="episode"] h1': 1}, 30, f"episode after reload ({value})")
        # with motion, a polaroid stays invisible until its act is reached: count, not visibility
        self.wait(lambda: self.css('[data-testid="polaroid"]'), 10, "polaroids in the page")

    def journal_motion(self) -> None:
        """M3 journal: reduced motion shows everything at once; with motion, polaroid
        cards drop in, act dots light up and the rail fills while reading,
        highlights are drawn in; then the dark theme."""
        self.motion("reduce")
        assert not self.d.execute_script("return !!document.querySelector('article.armed')"), "motion armed although reduced"
        chapters = len(self.css("section.story article.chapter"))
        assert len(self.css("section.story article.chapter.seen")) == chapters, "reduced motion: acts not all shown as read"
        assert all(p.value_of_css_property("opacity") == "1" for p in self.css('[data-testid="polaroid"]')), "reduced motion: hidden polaroid"
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", self.css('[data-testid="polaroid"]')[-1])
        self.shot("episode-reduced-motion")
        self.motion("no-preference")
        self.d.execute_script("window.scrollTo(0, 0)")
        time.sleep(0.5)
        armed = self.d.execute_script("return !!document.querySelector('article.armed')")
        chapters = len(self.css("section.story article.chapter"))
        seen_top = len(self.css("section.story article.chapter.seen"))
        fill_top = self.d.execute_script("return getComputedStyle(document.querySelector('.rail i')).transform")
        pols = self.css('[data-testid="polaroid"]')
        assert pols, "no polaroid cards in the episode"
        print(f"  journal: {chapters} acts, {len(pols)} polaroid(s), motion armed={armed}, acts read at the top={seen_top}")
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", pols[0])
        self.wait(lambda: pols[0].find_element(By.XPATH, "./ancestor::article[contains(@class,'chapter')]").get_attribute("class").count("seen"), 10, "the act with the photo is read")
        time.sleep(1.2)  # the drop-in animation
        cap = pols[0].find_element(By.TAG_NAME, "figcaption").text.strip()
        assert cap and pols[0].is_displayed(), "polaroid without caption"
        assert pols[0].value_of_css_property("opacity") == "1", "polaroid did not appear"
        kinds = [p.get_attribute("data-kind") for p in pols]
        print(f"  polaroids: {kinds}, first caption {cap!r}")
        self.shot("episode-polaroid")
        self.d.execute_script("window.scrollTo(0, document.body.scrollHeight)")
        self.wait(lambda: len(self.css("section.story article.chapter.seen")) == chapters, 10, "every act dot lit after reading to the end")
        fill_end = self.d.execute_script("return getComputedStyle(document.querySelector('.rail i')).transform")
        prog = self.d.execute_script("return getComputedStyle(document.querySelector('.progress')).transform")
        assert armed, "motion not armed with prefers-reduced-motion: no-preference"
        assert seen_top < chapters, f"all {chapters} acts lit before reading"
        if armed:
            assert fill_end != fill_top, f"the rail did not fill ({fill_top} -> {fill_end})"
            assert prog not in ("none", "matrix(0, 0, 0, 1, 0, 0)"), f"scroll progress did not move ({prog})"
        marks = self.css("section.story mark")
        time.sleep(1)
        if marks:
            size = marks[0].value_of_css_property("background-size")
            assert size.startswith("100%"), f"highlight not drawn in: {size}"
        self.shot("episode-end-of-day")
        # dark theme
        self.d.execute_script("window.scrollTo(0, 0)")
        def theme_to(name):
            for _ in range(4):
                if not self.shown('[data-action="theme"]'):
                    self.click(self.one('[data-action="me"]'))  # open your menu
                item = self.one('[data-action="theme"]')
                if name in item.text:
                    self.click(self.one('[data-action="me"]'))  # close it
                    return
                self.click(item)
                time.sleep(0.3)
            raise AssertionError(f"theme {name} not reached")
        theme_to("Dark")
        bg = self.d.execute_script("return getComputedStyle(document.body).backgroundColor")
        assert bg in ("rgb(25, 25, 25)",), f"dark theme background {bg}"
        self.shot("episode-dark")
        theme_to("Auto")

    def morning_and_single_instance(self, app: str, exe: str) -> None:
        """M3: the backup task's `--morning` and a toast click (`pipestory://episode/D`)
        reach the RUNNING app (single instance); the morning trigger builds D-1."""
        # morning at 04:00: D-1 is always due (never before the day has ended)
        self.settings_tab("app")
        auto = self.one("#a-autostart", 30)
        assert auto.is_selected(), "autostart should be on by default"
        self.click(auto)
        self.save_settings()
        self.wait(lambda: reg_value(RUN_KEY, "PipeStory") is None, 30, "autostart removed after unticking it")
        print("  autostart off: Run value removed")
        self.click(self.one("#a-autostart"))
        self.d.execute_script("const e = document.querySelector('#a-morning'); e.value = '04:00'; e.dispatchEvent(new Event('input', {bubbles: true}));")
        self.d.execute_script("document.querySelector('#a-morning').scrollIntoView({block: 'center'})")
        self.shot("settings-app")
        self.save_settings()
        self.wait(lambda: reg_value(RUN_KEY, "PipeStory") and "T04:00:00" in (task_xml() or ""), 30, "autostart back on and the task at 04:00")
        assert 'morning_time = "04:00"' in (DATA / "pipestory.toml").read_text(encoding="utf-8")
        # yesterday gets a simulated day, then the "backup task" fires while the app runs
        h = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        from datetime import date, timedelta

        yday = (date.fromisoformat(h["today"]) - timedelta(days=1)).isoformat()
        sim_home = Path(os.environ.get("RUNNER_TEMP", str(Path.home()))) / "pipestory-sim-yday"
        env = dict(os.environ, PIPESTORY_HOME=str(sim_home))
        subprocess.run([exe, "simulate", "--scenario", "rabbit-hole-morning", "--date", yday], env=env, check=True, capture_output=True)
        (DATA / "spool" / f"{yday}.jsonl").write_bytes((sim_home / "spool" / f"{yday}.jsonl").read_bytes())
        before = app_processes()
        assert len(before) == 1, f"expected one app process, got {before}"
        r = subprocess.run([app, "--morning"], timeout=60)
        print(f"  second launch with --morning exited with {r.returncode}")
        self.nav("home")
        self.wait(lambda: len(self.css('[data-testid="feed-card"]')) >= 2, 240, "the morning build of yesterday (the feed)")
        assert app_processes() == before, f"a second app instance stayed: {app_processes()}"
        log = (DATA / "logs" / "app.log").read_text(encoding="utf-8", errors="replace")
        assert '"action":"built"' in log.replace(" ", ""), "app.log has no morning build"
        print(f"  morning build of {yday} done in the running app")
        # a toast click for yesterday's episode: second launch with the link
        # episodes are told apart by their date label (two days can share a title)
        y_label = json.loads((DATA / "episodes" / f"{yday}.json").read_text(encoding="utf-8"))["date_label"].lower()
        t_label = json.loads((DATA / "episodes" / f"{h['today']}.json").read_text(encoding="utf-8"))["date_label"].lower()
        self.shot("home-feed")
        self.open_episode(h["today"])
        self.wait(lambda: t_label in self.eyebrow(), 20, "today's episode first")
        subprocess.run([app, f"pipestory://episode/{yday}"], timeout=60)
        self.wait(lambda: y_label in self.eyebrow(), 30, "the episode from the link")
        self.expect({'[data-testid="episode"] h1': 1, 'nav.epnav button': 1}, 30, "yesterday's episode")
        self.wait(lambda: self.css('[data-testid="polaroid"]'), 10, "yesterday's polaroids")  # hidden until reached (motion on)
        assert app_processes() == before
        self.shot("episode-from-link")
        # episode navigation: next -> today
        self.click(self.one("nav.epnav button.next"))
        self.wait(lambda: t_label in self.eyebrow(), 20, "next episode (today)")
        self.click(self.one("nav.epnav button.prev"))
        self.wait(lambda: y_label in self.eyebrow(), 20, "previous episode (yesterday)")
        print("  link and prev/next navigation ok")
        # closing the window keeps the app in the tray; a plain second launch brings it back
        pid = before[0]
        assert main_window_visible(pid)
        close_window(main_window(pid))
        self.wait(lambda: not main_window_visible(pid), 15, "the window to hide")
        assert app_processes() == before, "closing the window quit the app"
        subprocess.run([app], timeout=60)
        self.wait(lambda: main_window_visible(pid), 15, "the window to come back on a second launch")
        assert app_processes() == before
        print("  close -> hidden in the tray, second launch -> shown again (one process)")
        self.shot("window-back-from-tray")

    def notes(self, exe: str) -> None:
        """M4: Settings > Voice notes (tiny model for CI), a text note with a promise on
        yesterday's episode, a voice note on today's through the fake microphone
        (speech fixture), the speech model download with progress, the transcript,
        playback, and the next build remembering the promise."""
        self.settings_tab("capture")
        # Settings reloads after the window came back from the tray, right after a morning
        # build: 15 s on a quiet runner, once over 30 s
        sel = self.one("#v-model", 90)
        self.d.execute_script("arguments[0].value = 'tiny'; arguments[0].dispatchEvent(new Event('change', {bubbles: true}));", sel)
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", sel)
        self.shot("settings-voice")
        self.save_settings()
        assert 'whisper_model = "tiny"' in (DATA / "pipestory.toml").read_text(encoding="utf-8")
        h = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        from datetime import date, timedelta

        today = h["today"]
        yday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
        y_label = json.loads((DATA / "episodes" / f"{yday}.json").read_text(encoding="utf-8"))["date_label"].lower()
        self.open_episode(today)
        if y_label not in self.eyebrow():
            self.click(self.one("nav.epnav button.prev"))
            self.wait(lambda: y_label in self.eyebrow(), 20, "yesterday's episode")
        # a text note with a promise
        # the commentary reloads its notes when the episode settles and then forgets an open editor:
        # click again until the editor stays open
        for _ in range(4):
            self.click(self.button("✎ Write a note"))
            time.sleep(1.5)
            if self.css("#note-text"):
                break
        self.type_into("#note-text", "Long day but I'm proud of the release. Tomorrow I will write the release notes.")
        self.click(self.button("Save note"))
        self.wait(lambda: "release notes" in self.text('[data-testid="note"] .promise'), 60, "the text note with its promise")
        mood = self.text('[data-testid="note"] [data-testid="mood"]')
        assert mood, "no mood on the note"
        self.d.execute_script("document.querySelector('[data-testid=\"commentary\"]').scrollIntoView({block: 'start'})")
        self.shot("note-text")
        files = list((DATA / "media" / yday).glob("note-*.json"))
        assert any(not f.name.endswith((".insights.json", ".transcript.json")) for f in files), "no note file"
        print(f"  text note on {yday}: mood {mood!r}")
        # a voice note on today's episode
        self.click(self.one("nav.epnav button.next"))
        self.wait(lambda: self.eyebrow() and y_label not in self.eyebrow(), 20, "today's episode")
        self.click(self.button("🎙 Record a voice note"))
        self.wait(lambda: "Recording" in self.text(".recbar"), 15, "recording started")
        self.shot("note-recording")
        time.sleep(12)
        self.click(self.button("Stop and save"))
        self.wait(lambda: self.css('[data-testid="need-model"] button') or self.css('[data-testid="note"][data-kind="voice"] blockquote'), 60, "the speech model offer")
        if self.css('[data-testid="need-model"] button'):
            offer = self.text('[data-testid="need-model"]')
            assert "MB" in offer and "tiny" in offer, offer
            self.shot("speech-model-offer")
            self.click(self.css('[data-testid="need-model"] button')[0])
            self.wait(lambda: "%" in self.text('[data-testid="need-model"]'), 60, "download progress")
            self.shot("speech-model-download")
        self.wait(lambda: self.css('[data-testid="note"][data-kind="voice"] blockquote'), 600, "the transcript of the voice note")
        said = self.text('[data-testid="note"][data-kind="voice"] blockquote')
        print(f"  voice note transcript: {said[:120]!r}")
        assert "country" in said.lower(), f"unexpected transcript {said!r}"
        self.click(self.one('[data-testid="note"][data-kind="voice"] [data-testid="tp-open"]'))
        self.wait(lambda: self.css('[data-testid="note"][data-kind="voice"] audio'), 20, "the audio player")
        # the transcript is word-timed (whisper.cpp tokens) and follows the audio
        self.wait(lambda: self.css('[data-testid="tp-words"] button.w'), 20, "the synced transcript words")
        spoken = self.text('[data-testid="tp-words"]').lower()
        assert "country" in spoken and self.css('[data-testid="tp-time"]'), spoken
        self.click(self.css('[data-testid="tp-words"] button.w')[-1])  # click a word: seek and play
        dur = self.d.execute_script("const a = document.querySelector('[data-testid=\"note\"][data-kind=\"voice\"] audio'); return new Promise(r => { if (a.readyState >= 1) r(a.duration); else a.onloadedmetadata = () => r(a.duration); setTimeout(() => r(-1), 5000); });")
        print(f"  playback: audio element with {dur} s")
        self.d.execute_script("document.querySelector('[data-testid=\"note\"][data-kind=\"voice\"]').scrollIntoView({block: 'center'})")
        # nothing drawn over the note header (the timeline's act dot once leaked in through a shared class)
        stray = self.d.execute_script(
            "return [...document.querySelectorAll('[data-testid=\"note\"] header *')]"
            ".map(e => getComputedStyle(e, '::after').content).filter(c => c && c !== 'none' && c !== 'normal')"
        )
        assert not stray, f"pseudo-elements drawn in the note header: {stray}"
        self.shot("note-voice-transcribed")
        folder = DATA / "media" / today
        assert list(folder.glob("note-*.webm")) and list(folder.glob("note-*.transcript.json")) and not list(folder.glob("*.16k.wav"))
        # the next build remembers yesterday's promise
        self.health()
        self.click(self.button("Build today's episode"))
        self.wait(lambda: "done" in self.text(".job p") or "did not finish" in self.text(".job p") or self.css('[data-testid="episode"]'), 300, "rebuild")
        self.one('[data-testid="episode"]', 60)
        self.wait(lambda: "promised" in self.text(".prev").lower(), 30, "previously-on with the promise")
        self.d.execute_script("window.scrollTo(0, 0)")
        self.shot("episode-remembers-the-promise")
        print(f"  previously on: {self.text('.prev')[:160]!r}")

    def screenshots(self, exe: str) -> None:
        """M5: Settings > Screenshots on; the collector captures a Notepad window with
        an email (blurred by Windows OCR) and refuses a protected title; the shot is
        chosen for a beat of today's episode; Remove photo puts the card back."""
        self.nav("settings")
        self.one('[data-stab="capture"]', 90)  # Settings loads through the CLI; slow right after the speech-model download
        self.settings_tab("capture")
        box = self.one("#s-on", 30)
        assert not box.is_selected(), "screenshots must be off by default"
        self.click(box)
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", box)
        self.shot("settings-screenshots")
        self.save_settings()
        assert re.search(r"(?ms)^\[screenshots\].*?^enabled = true", (DATA / "pipestory.toml").read_text(encoding="utf-8")), "screenshots not on"
        col = str(Path(exe).with_name("pipestory-collector.exe"))
        tmp = Path(os.environ.get("RUNNER_TEMP", str(Path.home())))
        note = tmp / "pipestory-ui-note.txt"
        note.write_text("Partition pruning works now\nContact budi.santoso@example.com about partition_v4.sql\n", encoding="utf-8")
        secret = tmp / "my password list.txt"
        secret.write_text("nothing to see\n", encoding="utf-8")
        procs = [subprocess.Popen(["notepad.exe", str(note)]), subprocess.Popen(["notepad.exe", str(secret)])]
        try:
            def shot(needle):
                r = subprocess.run([col, "shot", "--window", needle], capture_output=True, text=True, timeout=60)
                line = (r.stdout.strip().splitlines() or ["{}"])[-1]
                return r.returncode, json.loads(line)
            self.wait(lambda: shot("my password list")[0] != 6, 30, "the Notepad windows")
            code, res = shot("my password list")
            print(f"  protected window: exit {code} {res}")
            assert code == 4 and res["reason"] == "protected title", res
            code, res = shot("pipestory-ui-note")
            print(f"  shot of the Notepad window: exit {code} {res}")
            assert code == 0 and res["ok"], res
            assert res["ocr_redactions"] >= 1, f"the email was not blurred: {res}"
            meta_p = Path(res["file"])
            jpg = meta_p.with_suffix(".jpg")
            assert jpg.exists() and jpg.read_bytes()[:2] == b"\xff\xd8"
            shutil.copy(jpg, self.out / "screenshot-as-saved.jpg")
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            assert "budi.santoso" not in meta["ocr_text"] and "[redacted]" in meta["ocr_text"], meta["ocr_text"]
        finally:
            for p in procs:
                p.kill()
        # put the shot inside today's setup beat, then rebuild
        h = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        today = h["today"]
        ep = json.loads((DATA / "episodes" / f"{today}.json").read_text(encoding="utf-8"))
        beat = ep["beats"][0]
        from datetime import datetime, timedelta, timezone

        local = datetime.fromisoformat(f"{today}T{beat['start']}:00") + timedelta(minutes=1)
        meta["captured_utc"] = (local - timedelta(hours=7)).replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta_p.write_text(json.dumps(meta), encoding="utf-8")
        self.health()
        self.click(self.button("Build today's episode"))
        self.wait(lambda: "done" in self.text(".job p") or "did not finish" in self.text(".job p") or self.css('[data-testid="episode"]'), 300, "rebuild")
        self.one('[data-testid="episode"]', 60)
        self.wait(lambda: self.css('[data-testid="polaroid"][data-kind="shot"] img.shot'), 60, "the screenshot polaroid")
        pol = self.css('[data-testid="polaroid"][data-kind="shot"]')[0]
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", pol)
        time.sleep(1.2)
        self.shot("episode-screenshot-polaroid")
        btn = pol.find_element(By.CSS_SELECTOR, "button.remove")
        self.d.execute_script("arguments[0].click()", btn)
        self.d.execute_script("arguments[0].click()", pol.find_element(By.CSS_SELECTOR, "button.remove"))
        self.wait(lambda: not self.css('[data-testid="polaroid"][data-kind="shot"]'), 60, "the photo removed (card back)")
        assert not jpg.exists(), "Remove photo left the file"
        self.shot("episode-photo-removed")
        print("  screenshot chosen for the setup beat, shown, removed; the card came back")

    def looking_back(self, exe: str) -> None:
        """M6: star an episode and an act, the proud-moments shelf, a season finale and
        a month recap, "On this day" from a year ago, export PDF / Markdown / JSON."""
        h = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        today = h["today"]
        # a day one year ago, built like any other day
        from datetime import date

        t = date.fromisoformat(today)
        ago = t.replace(year=t.year - 1) if not (t.month == 2 and t.day == 29) else t.replace(year=t.year - 1, day=28)
        sim = Path(os.environ.get("RUNNER_TEMP", str(Path.home()))) / "pipestory-sim-ago"
        subprocess.run([exe, "simulate", "--scenario", "late-night", "--date", ago.isoformat()], env=dict(os.environ, PIPESTORY_HOME=str(sim)), check=True, capture_output=True)
        (DATA / "spool" / f"{ago}.jsonl").write_bytes((sim / "spool" / f"{ago}.jsonl").read_bytes())
        subprocess.run([exe, "run", "--date", ago.isoformat(), "--no-toast"], check=True, capture_output=True, timeout=300)
        ago_label = json.loads((DATA / "episodes" / f"{ago}.json").read_text(encoding="utf-8"))["date_label"].lower()
        t_label = json.loads((DATA / "episodes" / f"{today}.json").read_text(encoding="utf-8"))["date_label"].lower()
        # today's episode: On this day, stars
        self.d.execute_script("location.reload()")
        self.open_episode(today)
        self.wait(lambda: t_label in self.eyebrow() and not self.eyebrow().startswith("episode 1 "), 30, "today's episode")
        self.wait(lambda: self.css('[data-testid="onthisday"]'), 30, "On this day")
        assert "a year ago" in self.text('[data-testid="onthisday"]'), self.text('[data-testid="onthisday"]')
        self.click(self.one('[data-testid="star-episode"]'))
        self.wait(lambda: self.one('[data-testid="star-episode"]').get_attribute("aria-pressed") == "true", 20, "episode starred")
        act_star = self.css("section.story article.chapter .kicker button.star")[0]
        self.click(act_star)
        self.wait(lambda: self.css("section.story article.chapter .kicker button.star")[0].get_attribute("aria-pressed") == "true", 20, "act starred")
        self.d.execute_script("window.scrollTo(0, 0)")
        self.shot("episode-starred-on-this-day")
        self.click(self.css('[data-testid="onthisday"] button')[0])
        # the day a year ago is the oldest episode: number 1 (labels carry no year)
        self.wait(lambda: self.eyebrow().startswith(f"episode 1 · {ago_label}"), 20, "the episode from a year ago")
        print(f"  on this day: {ago} ({ago_label})")
        # Looking back
        self.nav("lookback")
        self.wait(lambda: self.h1() == "Looking back", 20, "Looking back page")
        self.wait(lambda: len(self.shown('[data-testid="shelf"] .moment')) >= 2, 30, "two proud moments on the shelf")
        self.shot("looking-back-shelf")
        self.click(self.button(f"Season {t.year} (" + str(len([1 for p in (DATA / 'episodes').glob(f'{t.year}-*.json')])) + ")"))
        self.wait(lambda: self.css('[data-testid="summary"][data-kind="year"] h2'), 120, "the season finale")
        fin = self.text('[data-testid="summary"]').lower()  # the eyebrow is uppercase
        assert "season finale" in fin and "recurring cast" in fin, fin
        self.d.execute_script("document.querySelector('[data-testid=\"summary\"]').scrollIntoView({block: 'start'})")
        self.shot("season-finale")
        months = [b for b in self.shown('[data-testid="periods"] .chips button') if b.text.startswith(t.strftime("%B"))]
        self.click(months[0])
        self.wait(lambda: self.css('[data-testid="summary"][data-kind="month"] h2'), 120, "the month recap")
        print(f"  season finale and month recap: {self.text('[data-testid=summary] h2')!r}")
        # export
        for fmt, magic in (("pdf", b"%PDF-"), ("md", b"PK"), ("json", b"PK")):
            sel = self.one("#x-format")
            self.d.execute_script(f"arguments[0].value = '{fmt}'; arguments[0].dispatchEvent(new Event('change', {{bubbles: true}}));", sel)
            self.d.execute_script("const f = document.querySelector('#x-from'); f.value = arguments[0]; f.dispatchEvent(new Event('input', {bubbles: true}));", ago.isoformat())
            ext = {"pdf": ".pdf", "md": ".md.zip", "json": ".json.zip"}[fmt]
            self.click(self.button("Export"))
            self.wait(lambda: self.text('[data-testid="exported"]').strip().endswith(ext), 120, f"{fmt} export")
            path = Path(re.search(r": (.+)$", self.text('[data-testid="exported"]')).group(1).strip())
            assert path.exists() and path.read_bytes()[:len(magic)] == magic, path
            if fmt == "pdf":
                shutil.copy(path, self.out / "book.pdf")
                self.d.execute_script("document.querySelector('[data-testid=\"export\"]').scrollIntoView({block: 'center'})")
                self.shot("export-pdf")
            print(f"  export {fmt}: {path.name} ({path.stat().st_size} bytes)")

    def open_day(self, day: str) -> None:
        """0.9: the day's row on Home; the tab the last day was read in stays selected."""
        self.open_episode(day)
        self.wait(lambda: self.css('[data-testid="mode-tabs"]'), 30, "the day tabs")

    def mode_tab(self, mode: str, timeout=240) -> None:
        """Open a day's tab; the first open builds the page through the pipeline CLI."""
        self.d.execute_script("window.scrollTo(0, 0)")
        self.click(self.one(f'[data-testid="mode-tab-{mode}"]'))
        self.wait(lambda: self.css(f'[data-testid="mode-page-{mode}"]') or self.css('[role="tabpanel"] .notice.err'), timeout, f"the {mode} page")
        assert not self.css('[role="tabpanel"] .notice.err'), self.text('[role="tabpanel"] .notice.err')

    def modes(self, exe: str) -> None:
        """M7: Data, Portfolio, Learner and Balance tabs on a day: content, confirming a
        portfolio entry (and the roll-up), and answering yesterday's review question today."""
        h = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        today = h["today"]
        from datetime import date, timedelta

        yday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
        self.d.execute_script("location.reload()")
        self.open_day(today)
        tabs = [b.text for b in self.shown('[data-testid="mode-tabs"] [role="tab"]')]
        assert tabs == ["Story", "Data", "Portfolio", "Learner", "Balance"], tabs
        assert not (DATA / "episodes" / "modes" / f"{today}.data.json").exists(), "a mode page was built before it was opened"
        # Data
        self.mode_tab("data")
        self.expect({'[data-testid="data-metrics"] tbody tr': 5, '[data-testid="data-commentary"]': 1, '[data-testid="chart-hourly"]': 1,
                     '[data-testid="chart-trend"]': 1, '[data-testid="chart-apps"] li': 1}, 10, "the Data page")
        assert len(self.text('[data-testid="data-commentary"]')) > 10
        # no averages without a baseline, and no baseline message next to averages
        meta = self.text(".modepage .mode-meta")
        avgs = [td.text for td in self.css('[data-testid="data-metrics"] tbody td:nth-child(3)')]
        if "Baselines appear" in meta:
            assert all(a in ("–", "") for a in avgs), avgs
        else:
            assert any(a not in ("–", "") for a in avgs), (meta, avgs)
        assert (DATA / "episodes" / "modes" / f"{today}.data.json").exists()
        self.shot("mode-data")
        self.d.execute_script("document.documentElement.dataset.theme = 'dark'")
        self.shot("mode-data-dark")
        self.d.execute_script("delete document.documentElement.dataset.theme")
        # Portfolio: confirm the first entry, then the week's roll-up
        self.mode_tab("portfolio")
        self.expect({'[data-testid="pf-entry"]': 1, '[data-testid="pf-confirm"]': 1}, 10, "portfolio candidates")
        first = self.css('[data-testid="pf-entry"]')[0]
        title = first.find_element(By.CSS_SELECTOR, "h3").text.strip()
        self.shot("mode-portfolio-pending")
        self.click(self.css('[data-testid="pf-confirm"]')[0])
        self.wait(lambda: self.css('[data-testid="pf-entry"]')[0].get_attribute("data-status") == "confirmed", 120, "the entry confirmed")
        listed = json.loads(subprocess.run([exe, "portfolio", "list"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        assert [e["title"] for e in listed["entries"]] == [title], listed
        self.click(self.one('[data-testid="rollup-week"]'))
        self.expect({'[data-testid="rollup-bullets"] li': 1, '[data-testid="rollup-linkedin"] textarea': 1}, 180, "the week's roll-up")
        self.shot("mode-portfolio-confirmed-rollup")
        print(f"  portfolio: confirmed {title!r}")
        # Balance
        self.mode_tab("balance")
        self.expect({'[data-testid="balance-tiles"] > div': 4, '[data-testid="balance-reflection"]': 1}, 10, "the Balance page")
        self.shot("mode-balance")
        # Learner: yesterday's page makes review questions; today they are due
        self.mode_tab("learner")
        self.expect({'[data-testid="learner-tiles"]': 1, '[data-testid="learner-review"]': 1}, 10, "the Learner page")
        # yesterday: something learned, said in a note (notes feed every mode); the day is rebuilt with it
        r = subprocess.run([exe, "notes", "add", "--date", yday, "--kind", "text", "--json"], input="Today I learned that QUALIFY filters window results in DuckDB.",
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        subprocess.run([exe, "run", "--date", yday, "--force", "--no-toast"], check=True, capture_output=True, timeout=300)
        self.open_day(yday)
        self.wait(lambda: self.css('[data-testid="til-card"]'), 240, "yesterday's today-I-learned cards")
        self.wait(lambda: re.search(r"[1-9]\d* topics?", self.text('[data-testid="learning-tile"]')), 30, "the topic count on the Learning tile")
        self.wait(lambda: self.text('[data-testid="streak-tile"] b').strip() not in ("", "0"), 30, "a learning streak (a day with a TIL note is a learning day)")
        self.shot("mode-learner-yesterday")
        self.open_day(today)
        self.wait(lambda: self.css('[data-testid="review-card"]'), 240, "yesterday's question, due today")
        q = self.css('[data-testid="review-card"] .q')[0].text
        assert not q.endswith(". about?") and "today i learned" not in q.lower(), q
        # the card gives nothing away before "Show answer": not the answer, not the note's sentence
        due0 = json.loads(subprocess.run([exe, "learner", "due", "--on", today], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])["due"]
        card0 = next(c for c in due0 if c["question"] == q)
        shown_before = self.css('[data-testid="review-card"]')[0].text
        assert card0["answer"] not in shown_before and card0["topic"] not in shown_before, (shown_before, card0["answer"], card0["topic"])
        label = self.text('[data-testid="review-card"] [data-testid="review-label"]').lower()  # eyebrows are uppercase in CSS
        assert "duckdb" in label and card0["answer"].lower() not in label, label
        # the learning bar's label is fully inside the bar
        box = self.d.execute_script("const r = document.querySelector('.ratio').getBoundingClientRect(), s = document.querySelector('.ratio span').getBoundingClientRect();"
                                    "return [r.top, r.bottom, s.top, s.bottom];")
        assert box[2] >= box[0] - 0.5 and box[3] <= box[1] + 0.5, f"learning label clipped: {box}"
        self.shot("mode-learner-review-due")
        self.click(self.button("Show answer"))
        self.wait(lambda: self.css('[data-testid="review-answer"]'), 10, "the answer shown")
        after = self.css('[data-testid="review-card"]')[0].text
        assert card0["answer"] in after and card0["topic"] in after, after
        self.shot("mode-learner-answer-shown")
        self.click(self.css('[data-testid="review-remembered"]')[0])
        self.wait(lambda: self.css('[data-testid="review-answered"] li'), 60, "the answer saved")
        due = json.loads(subprocess.run([exe, "learner", "due", "--on", today], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        assert q not in [c["question"] for c in due["due"]], "the answered question is still due today"
        self.shot("mode-learner-answered")
        print(f"  learner: answered {q!r} today")
        self.click(self.one('[data-testid="mode-tab-story"]'))
        self.one('[data-testid="episode"]')
        # 0.14: today's Chrome time is simulated (no exe path); record Chrome's real path in
        # apps.json as the collector does when it sees Chrome, so Stats extracts its real icon
        self.record_real_exe("chrome.exe", [Path(os.environ.get(v, "")) / "Google" / "Chrome" / "Application" / "chrome.exe" for v in ("ProgramFiles", "ProgramFiles(x86)")])
        # 0.11: Stats in the sidebar opens its own page (pipestory stats, read-only, no storyteller)
        self.nav("stats")
        self.wait(lambda: self.css('[data-testid="stats-story"]'), 120, "Stats -> the Stats page")
        assert self.text('[data-testid="stats-story"]').strip(), "the Stats page has its paragraph"
        self.shot("stats-today")
        self.real_icons()
        when = self.text('[data-testid="stats-when"]')
        self.click(self.one('[data-period="week"]'))
        self.wait(lambda: self.text('[data-testid="stats-when"]') != when, 120, "Stats -> Week")
        self.shot("stats-week")
        self.nav("home")

    def record_real_exe(self, key: str, candidates: list[Path]) -> None:
        exe = next((c for c in candidates if c.is_file()), None)
        assert exe, f"no {key} on this runner ({[str(c) for c in candidates]})"
        f = DATA / "apps.json"
        try:
            paths = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            paths = {}
        paths[key] = str(exe)
        f.write_text(json.dumps(paths, indent=2), encoding="utf-8")
        print(f"  apps.json: {key} -> {exe}")

    def real_icons(self) -> None:
        """0.14: apps the collector recorded on this PC (apps.json: key -> exe path) show
        their exe's own icon on Stats, extracted by the app (src-tauri/src/icons.rs) and
        cached in icons/pc/. Each must be a real picture: 48 px, drawn, more than one colour."""
        try:
            paths = json.loads((DATA / "apps.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            paths = {}
        print(f"  apps.json: {sorted(paths)}")
        self.wait(lambda: self.css('[data-testid="stats-apps"] img[data-icon]'), 90, "a real app icon on Stats")
        time.sleep(2)  # the rest of the batch
        rows = self.d.execute_script("""
          return [...document.querySelectorAll('[data-testid="stats-apps"] [data-app]')].map((b) => {
            const i = b.querySelector('img[data-icon]');
            if (!i) return { app: b.dataset.app };
            const c = document.createElement('canvas');
            c.width = i.naturalWidth; c.height = i.naturalHeight;
            const x = c.getContext('2d');
            x.drawImage(i, 0, 0);
            const d = x.getImageData(0, 0, c.width, c.height).data;
            const s = new Set(); let n = 0;
            for (let k = 0; k < d.length; k += 4) if (d[k + 3] > 32) { n++; s.add(((d[k] >> 3) << 15) | ((d[k + 1] >> 3) << 10) | ((d[k + 2] >> 3) << 5) | (d[k + 3] >> 5)); }
            return { app: b.dataset.app, w: i.naturalWidth, h: i.naturalHeight, drawn: n, colors: s.size, src: i.src };
          });""")
        good = []
        for r in rows:
            if "src" not in r:
                print(f"  stats: {r['app']}: letter tile")
                continue
            print(f"  stats: {r['app']}: icon {r['w']}x{r['h']}, {r['drawn']} pixels drawn, {r['colors']} colours")
            if r["src"].startswith("data:image/png;base64,"):
                (self.out / f"real-icon-{re.sub(r'[^A-Za-z0-9._-]', '_', r['app'])}.png").write_bytes(base64.b64decode(r["src"].split(",", 1)[1]))
            if r["w"] == 48 and r["h"] == 48 and r["drawn"] * 20 >= 48 * 48 and r["colors"] >= 4:
                good.append(r["app"])
        assert good, f"no real (48 px, drawn, more than one colour) icon on Stats: {[(r['app'], r.get('colors')) for r in rows]}"
        assert "Chrome" in good, f"Chrome shows its own icon ({good})"
        cached = list((DATA / "icons" / "pc").glob("*.png"))
        assert cached, "the extracted icons are cached in icons/pc/"
        print(f"  real icons on Stats: {good}; {len(cached)} cached in icons/pc/")
        self.d.execute_script("document.querySelector('[data-testid=\"stats-apps\"]').scrollIntoView({block: 'center'})")
        time.sleep(0.5)
        self.shot("stats-real-icons")

    def data_folder_button(self) -> None:
        self.settings_tab("advanced")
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

        self.settings_tab("phone")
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
        # reachability check: listener up, firewall rule and network profile assessed, and
        # the TLS connection above counted as a phone connection
        self.click(self.button("Check again", "//section[@aria-label='Phone reachability']"))
        self.wait(lambda: self.css("[data-check=listener].ok") and self.css("[data-check=firewall]") and self.css("[data-check=seen].ok"), 60, "the reachability checks")
        states = {e.get_attribute("data-check"): next((c for c in e.get_attribute("class").split() if c in ("ok", "warn", "fail")), "?")
                  for e in self.css("li.check[data-check]")}
        print(f"  reachability: {states}")
        fw = self.css("[data-check=firewall]")[0].text
        assert "Firewall" in fw, fw
        self.d.execute_script("document.querySelector('[aria-label=\"Phone reachability\"]').scrollIntoView({block: 'start'});")
        self.shot("settings-phone-reachability")
        self.click(self.d.find_element(By.XPATH, "//fieldset[@aria-label='Phone companion']//input[@type='checkbox']"))
        self.wait(lambda: not self.css("code.paircode"), 30, "the pairing code gone")
        state = json.loads((DATA / "sync" / "state.json").read_text(encoding="utf-8"))
        assert state.get("enabled") is False, state
        log = (DATA / "logs" / "sync.log").read_text(encoding="utf-8")
        assert "service started" in log and "service stopped" in log, log

    # ------------------------------------------------------------ 0.7: souls --
    def custom_soul(self, exe: str) -> None:
        """Settings -> Storytellers: inline errors, a new soul, its preview (fake storyteller,
        nothing saved), Save writes souls/<slug>.md, Duplicate of a built-in, Export; then the
        episode's voice switcher offers the soul and rewrites today's episode with it."""
        self.settings_tab("storytellers")
        box = self.one('[data-testid="souls"]', 30)
        self.wait(lambda: len(self.css('[data-testid="souls"] li[data-soul]')) >= 3, 30, "the built-in storytellers")
        self.d.execute_script("arguments[0].scrollIntoView({block: 'start'});", box)
        self.shot("settings-storytellers")
        # Duplicate a built-in voice as a starting point
        self.click(self.css('[data-testid="souls"] li[data-soul="roast"] [data-action="duplicate"]')[0])
        self.wait(lambda: self.one("#soul-name").get_attribute("value") == "Roast (copy)", 30, "a copy of Roast in the editor")
        assert self.one("#soul-personality").get_attribute("value"), "the copy has Roast's personality"
        self.click(self.button("Cancel", "//div[@data-testid='soul-editor']"))
        # a new one: errors inline while typing
        self.click(self.one('[data-action="new-soul"]'))
        self.one('[data-testid="soul-editor"]')
        save = self.one('[data-action="save-soul"]')
        assert not save.is_enabled(), "Save must wait for a name"
        ph = self.one("#soul-name").get_attribute("placeholder")
        assert ph.startswith("e.g. "), f"the name placeholder reads like a value: {ph!r}"
        assert self.css('[data-required="soul-name"]'), "the name is not labelled Required"
        self.wait(lambda: self.d.find_elements(By.ID, "err-name"), 10, "the inline name error")
        self.type_into("#soul-desc", "x" * 170)
        self.wait(lambda: self.d.find_elements(By.ID, "err-description"), 10, "the inline length error")
        self.d.execute_script("arguments[0].scrollIntoView({block: 'center'});", self.one('[data-testid="soul-editor"]'))
        self.shot("soul-editor-errors")
        self.type_into("#soul-name", "Mbak Senja")
        self.type_into("#soul-desc", "Penyiar radio malam yang membacakan harimu seperti request lagu")
        self.type_into("#soul-personality", "Hangat, pelan, sedikit nostalgia. Ngobrol seperti ke pendengar setia.")
        self.type_into("#soul-always", "tutup tiap babak dengan dedikasi lagu")
        self.type_into("#soul-never", "menyindir jam tidur")
        self.type_into("#soul-avoid", "gaji")
        self.wait(lambda: not self.css(".editor .field-error"), 10, "no errors left")
        self.click(self.one('[data-action="preview-soul"]'))
        self.wait(lambda: self.css('[data-testid="soul-preview"] h4') or self.css('[data-testid="soul-preview"] .notice'), 180, "the preview")
        assert self.css('[data-testid="soul-preview"] h4'), self.text('[data-testid="soul-preview"]')
        assert not (DATA / "souls" / "mbak-senja.md").exists(), "a preview saved the soul"
        self.d.execute_script("document.querySelector('[data-testid=\"soul-preview\"]').scrollIntoView({block: 'center'})")
        self.shot("soul-preview")
        self.click(self.one('[data-action="save-soul"]'))
        try:
            self.wait(lambda: (DATA / "souls" / "mbak-senja.md").exists() and self.css('[data-testid="souls"] li[data-soul="mbak-senja"]'), 60, "the soul saved")
        except AssertionError:
            print(f"  souls dir: {sorted(p.name for p in (DATA / 'souls').glob('*')) if (DATA / 'souls').exists() else 'missing'}")
            print(f"  list: {[e.get_attribute('data-soul') for e in self.css('[data-testid=souls] li[data-soul]')]}; editor open: {bool(self.css('[data-testid=soul-editor]'))}")
            print(f"  souls section: {self.text('[data-testid=souls]')[:600]!r}")
            raise
        text = (DATA / "souls" / "mbak-senja.md").read_text(encoding="utf-8")
        assert text.startswith('---\nname: "Mbak Senja"') and "# Avoid topics" in text and "- gaji" in text, text[:300]
        self.click(self.css('[data-testid="souls"] li[data-soul="mbak-senja"] [data-action="export"]')[0])
        self.wait(lambda: "mbak-senja.md" in self.text('[data-testid="soul-exported"]'), 30, "the soul exported")
        self.shot("settings-storytellers-saved")
        # the episode: the soul is offered next to the built-ins and writes the episode
        self.d.execute_script("location.reload()")
        self.open_episode()
        self.wait(lambda: self.css('.persona button[data-voice="mbak-senja"]'), 60, "the soul in the voice switcher")
        self.click(self.css('.persona button[data-voice="mbak-senja"]')[0])
        self.wait(lambda: self.css('.persona button[data-voice="mbak-senja"][aria-pressed="true"]'), 180, "the episode told by the soul")
        self.wait(lambda: "Mbak Senja" in self.text('[data-testid="byline"]'), 30, "the soul in the byline")
        # the episode on screen (newest), not "today": the story day can turn over at 04:00 during the run
        shown = json.loads((DATA / "episodes" / "index.json").read_text(encoding="utf-8"))["episodes"][0]["story_date"]
        doc = json.loads((DATA / "episodes" / f"{shown}.json").read_text(encoding="utf-8"))
        assert doc["voice"] == "mbak-senja" and doc["soul"]["name"] == "Mbak Senja" and doc["soul"]["hash"], doc.get("soul")
        self.d.execute_script("window.scrollTo(0, 0)")
        self.shot("episode-custom-soul")
        print(f"  soul: {doc['title']!r} [{doc['validation_status']}], soul v{doc['soul']['version']} {doc['soul']['hash']}")

    # --------------------------------------------------------- 0.7: Indonesian --
    def indonesian(self, exe: str) -> None:
        """Settings -> Language: the app and its stories in Indonesian; every main screen
        in Indonesian with content checks: settings, health, a new Indonesian episode,
        looking back, phone companion, and the first-run wizard."""
        self.settings_tab("app")
        self.one("#l-app", 30)
        for sel, val in (("#l-app", "id"), ("#l-stories", "same")):
            self.d.execute_script(f"const s = document.querySelector('{sel}'); s.value = '{val}'; s.dispatchEvent(new Event('change', {{bubbles: true}}));")
        self.click(self.one('[data-action="save-settings"]'))
        self.wait(lambda: self.h1() == "Pengaturan", 30, "the app in Indonesian")
        self.settings_tab("app")
        assert '[language]\napp = "id"' in (DATA / "pipestory.toml").read_text(encoding="utf-8")
        self.open_drawer()
        nav = [b.text.strip().splitlines()[0].strip() for b in self.shown('.side [data-nav]')]
        self.shot("id-drawer")
        self.d.execute_script("document.querySelector('.scrim')?.click()")
        assert nav == ["Beranda", "Pustaka", "Kilas balik", "Statistik", "Catatan", "Pengaturan", "Kesehatan"], nav
        tabs = [b.text.strip() for b in self.css("[data-stab]")]
        assert tabs == ["Profil", "Pencerita", "Privasi", "Perekaman", "Musik", "HP", "Model AI", "Aplikasi", "Lanjutan"], tabs
        assert "Simpan sekarang" in self.text(".savebar") and "Bahasa aplikasi" in self.text('[data-testid="language"]')
        # 0.9 review: the status line follows the language switch ("Tersimpan.", never "Saved.")
        bar = self.text('.savebar [role="status"]')
        assert "Saved" not in bar and "Changes save" not in bar, f"English left in the Indonesian status line: {bar!r}"
        self.d.execute_script("window.scrollTo(0, 0)")
        self.shot("id-settings")
        self.settings_tab("storytellers")
        assert "Pencerita baru" in self.text('[data-testid="souls"]') and "Siapa yang menceritakan harimu" in self.text("main")
        self.shot("id-settings-storytellers")
        # 0.10.1 pickers in Indonesian
        self.settings_tab("privacy")
        self.click(self.one('details[data-sub="pv-apps"] > summary'))
        self.type_into("#pv-apps", "chr")
        self.one('#pv-apps-list [data-key="chrome.exe" i]', 120)
        panel = self.text('details[data-sub="pv-apps"] .sheet')
        assert "Aplikasi yang diabaikan sepenuhnya" in panel and "tidak pernah keluar dari PC ini" in panel, panel[:300]
        self.shot("id-settings-picker")
        self.d.find_element(By.ID, "pv-apps").send_keys(Keys.ESCAPE)
        self.click(self.one('details[data-sub="pv-apps"] [data-action="sub-done"]'))
        # Phone companion and reachability in Indonesian
        self.settings_tab("phone")
        box = self.d.find_element(By.XPATH, "//fieldset[@aria-label='Pendamping HP']//input[@type='checkbox']")
        self.click(box)
        self.wait(lambda: "pipestory-pair:v1?h=" in self.text("code.paircode"), 30, "a pairing code")
        self.wait(lambda: self.css("[data-check=listener].ok") and self.css("[data-check=firewall]"), 60, "the reachability checks")
        reach = self.text("section.reach").lower()
        assert "jangkauan hp" in reach and "pipestory sedang mendengarkan" in reach, reach[:300]
        assert "Di HP:" in self.text(".pairing")
        self.d.execute_script("document.querySelector('.pairing').scrollIntoView({block: 'start'});")
        self.shot("id-phone-companion")
        self.click(self.d.find_element(By.XPATH, "//fieldset[@aria-label='Pendamping HP']//input[@type='checkbox']"))
        self.wait(lambda: not self.css("code.paircode"), 30, "the pairing code gone")
        # Health in Indonesian (the pipeline's checks too: PIPESTORY_LANG from the app)
        self.nav("health")
        self.wait(lambda: self.h1() == "Cek kesehatan", 30, "Health in Indonesian")
        self.wait(lambda: len(self.css("ul.checks li.check")) >= 6 and "Mengecek" not in self.text("ul.checks"), 60, "health checks")
        labels = [li.find_element(By.TAG_NAME, "b").text.strip() for li in self.css("ul.checks li.check")]
        assert "Perekam" in labels and "File pengaturan" in labels and "Pencerita (LLM)" in labels, labels
        self.shot("id-health")
        # a new episode in Indonesian (story language = same as the app)
        self.click(self.one('[data-action="build-today"]'))
        self.wait(lambda: ("selesai" in self.text(".job p") or "tidak selesai" in self.text(".job p")) or self.css('[data-testid="episode"]'), 300, "the Indonesian build")
        assert not self.css(".job .notice.err"), self.text(".job")
        self.one('[data-testid="episode"]', 60)
        today = json.loads(subprocess.run([exe, "health", "--json"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])["today"]
        doc = json.loads((DATA / "episodes" / f"{today}.json").read_text(encoding="utf-8"))
        assert doc["language"] == "id" and doc["validation_status"] in ("passed", "retried"), (doc.get("language"), doc.get("validation_status"))
        # innerText follows CSS: eyebrows are uppercase
        self.wait(lambda: "sebelumnya di pipestory" in self.text(".prev").lower(), 30, "Indonesian episode labels")
        ep = self.text('[data-testid="episode"]').lower()
        assert "dibintangi" in ep and "di episode berikutnya" in ep and "komentar sutradara" in ep, ep[:400]
        assert any(d in self.eyebrow() for d in ("senin", "selasa", "rabu", "kamis", "jumat", "sabtu", "minggu")), self.eyebrow()
        assert any(w in ep for w in ("pukul", "jam ")), self.text("section.coldopen")
        stats = self.text(".strip .stats").lower()
        assert "di layar" in stats and (" j" in stats or " m" in stats), stats
        self.d.execute_script("window.scrollTo(0, 0)")
        self.shot("id-episode")
        self.d.execute_script("document.querySelector('[data-testid=\"commentary\"]').scrollIntoView({block: 'center'})")
        assert "rekam catatan suara" in self.text('[data-testid="commentary"]').lower()
        self.shot("id-episode-commentary")
        # M7: the day's tabs in Indonesian; the Data page of today's (Indonesian) story
        tabs = [b.text for b in self.shown('[data-testid="mode-tabs"] [role="tab"]')]
        assert tabs[:4] == ["Cerita", "Data", "Portofolio", "Belajar"], tabs
        self.mode_tab("data")
        self.wait(lambda: "angka-angkanya" in self.text('[data-testid="mode-page-data"] h1').lower(), 30, "the Data page in Indonesian")
        page = json.loads((DATA / "episodes" / "modes" / f"{today}.data.json").read_text(encoding="utf-8"))
        assert page["language"] == "id" and page["metrics"][0]["label"] == "Waktu layar", (page["language"], page["metrics"][0]["label"])
        self.shot("id-mode-data")
        self.click(self.one('[data-testid="mode-tab-story"]'))
        self.my_style()
        # Looking back
        self.nav("lookback")
        self.wait(lambda: self.h1() == "Kilas balik", 30, "Looking back in Indonesian")
        self.wait(lambda: self.css('[data-testid="periods"]') and self.shown('[data-testid="shelf"] .moment'), 30, "Looking back content")
        lb = self.text("main").lower()
        assert "momen membanggakan" in lb and "ekspor" in lb and "musim " in lb, lb[:300]
        self.shot("id-looking-back")
        # the first-run wizard, in Indonesian (no settings file -> wizard; nothing saved)
        toml = DATA / "pipestory.toml"
        keep = toml.read_bytes()
        toml.rename(toml.with_name("pipestory.toml.e2e"))
        try:
            self.d.execute_script("location.reload()")
            self.one('section.wizard', 30)
            self.one("#l-app", 30)
            self.d.execute_script("const s = document.querySelector('#l-app'); s.value = 'id'; s.dispatchEvent(new Event('change', {bubbles: true}));")
            self.wait(lambda: self.h1() == "Pencerita", 30, "the wizard in Indonesian")
            assert "selamat datang di pipestory" in self.text(".wizard .eyebrow").lower() and "Lanjut" in self.text(".savebar")
            self.shot("id-wizard-1")
            self.click(self.d.find_element(By.XPATH, "//label[.//input[@name='provider' and @value='none']]"))
            self.click(self.one('[data-action="next"]'))
            self.wait(lambda: self.h1() == "Tentang kamu", 30, "wizard step 2 in Indonesian")
            self.shot("id-wizard-2")
        finally:
            if toml.exists():
                toml.unlink()
            toml.with_name("pipestory.toml.e2e").rename(toml)
            assert toml.read_bytes() == keep
        self.d.execute_script("location.reload()")
        self.wait(lambda: self.css('.side [data-nav]'), 30, "the app back from the wizard")
        print(f"  Indonesian: {doc['title']!r} [{doc['validation_status']}], prompt {doc['prompt_version']}")

    def my_style(self) -> None:
        """Write like me: a FICTIONAL style sample (never a real one) saved locally, the style
        card shown, a preview of Roast in that style (fake storyteller), the file only in style/."""
        sample = (Path(__file__).resolve().parents[2] / "pipeline" / "tests" / "fixtures" / "style" / "fictional-id.txt").read_text(encoding="utf-8")
        # 0.9: Settings > Storytellers > Write like me (a side panel)
        self.settings_tab("storytellers")
        self.click(self.one('details[data-sub="my-style"] > summary', 30))
        box = self.one('[data-testid="my-style"]', 30)
        assert box.is_displayed(), "the Write like me panel did not open"
        self.d.execute_script("const s = document.querySelector('#style-lang'); s.value = 'id'; s.dispatchEvent(new Event('change', {bubbles: true}));")
        self.d.execute_script("const e = document.querySelector('#style-text'); e.value = arguments[0]; e.dispatchEvent(new Event('input', {bubbles: true}));", sample)
        self.click(self.one('[data-action="style-save"]'))
        self.wait(lambda: self.css('[data-testid="style-card"]'), 30, "the style card")
        card = self.text('[data-testid="style-card"]')
        assert '"gue"' in card and "sih" in card, card
        f = DATA / "style" / "id.md"
        assert f.exists() and "kewalahan" in f.read_text(encoding="utf-8")
        self.d.execute_script("const s = document.querySelector('#style-voice'); s.value = 'roast'; s.dispatchEvent(new Event('change', {bubbles: true}));")
        # the card shows while the save is still finishing (button disabled): wait until it is enabled
        self.wait(lambda: self.one('[data-action="style-preview"]').is_enabled(), 30, "the preview button")
        self.click(self.one('[data-action="style-preview"]'))
        self.wait(lambda: self.css('[data-testid="style-preview"] h4'), 180, "the preview with my style")
        for ep in (DATA / "episodes").rglob("*.json"):
            assert "kewalahan" not in ep.read_text(encoding="utf-8"), f"the style sample leaked into {ep}"
        self.d.execute_script("document.querySelector('[data-testid=\"style-preview\"]').scrollIntoView({block: 'center'})")
        self.shot("id-write-like-me")
        self.click(self.one('details[data-sub="my-style"] [data-action="sub-done"]'))

    def close(self) -> None:
        try:
            self.d.quit()
        except WebDriverException:
            pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main() -> int:
    for st in (sys.stdout, sys.stderr):  # labels such as "✎ Write a note" on a cp1252 console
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
    ap.add_argument("--fake-mic", default=str(Path(__file__).resolve().parents[2] / "pipeline" / "tests" / "fixtures" / "audio" / "jfk.wav"))
    a = ap.parse_args()
    out = Path(a.out)
    t = UiTest(a.app, out, a.driver_url, a.edgedriver, a.attach_port, a.fake_mic)
    failure = None
    try:
        t.wizard()
        t.settings()
        t.pickers()
        t.claude_has_no_ollama_address()
        t.use_fake_llm()
        t.health_and_collector()
        t.add_simulated_morning(a.cli)
        t.build_episode()
        t.morning_and_single_instance(a.app, a.cli)
        t.notes(a.cli)
        t.screenshots(a.cli)
        t.looking_back(a.cli)
        t.modes(a.cli)
        t.data_folder_button()
        t.phone_companion()
        t.custom_soul(a.cli)
        t.indonesian(a.cli)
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
