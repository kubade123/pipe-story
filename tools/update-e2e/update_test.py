"""Desktop auto-update end to end (CI job `windows update e2e`; docs/RELEASING.md).

    python tools/update-e2e/update_test.py --old OLD-setup.exe --feed-dir feed --edgedriver msedgedriver.exe --out update-screenshots

The job builds an OLD PipeStory (lower version) whose compiled-in updater key is a test
key made in the job, and signs the NEW installer (the CI build of this commit) with that
test key (`feed/good/`) and with another key (`feed/bad/`). This script serves the feed
on 127.0.0.1 (the app is pointed at it with PIPESTORY_UPDATE_FEED) and drives the app:

1. automatic checks off -> no request at all (75 s, longer than the first check's delay)
2. switched on -> one GET of latest.json, nothing else sent -> the banner, What's new
3. a package signed with another key -> refused with a clear message, nothing changes
4. Install & restart from Settings › App -> the old app exits, the passive installer
   updates in place, the new version starts on the same page
5. after the update: the version, the data folder, the autostart Run value, the morning
   task, the firewall rule, the collector running again
Screenshots in --out (EN and ID), steps.json with what was asserted.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui-e2e"))
from ui_test import DATA, RUN_KEY, TASK, UiTest, app_processes, reg_value, task_xml  # noqa: E402

APP = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PipeStory" / "pipestory-app.exe"
COLLECTOR = APP.with_name("pipestory-collector.exe")


class Feed:
    """latest.json from feed/<mode>/, the installer from feed/; every request logged."""

    def __init__(self, root: Path, port: int):
        self.root, self.mode, self.log = root, "good", []
        feed = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                feed.log.append({"t": time.time(), "path": self.path, "ua": self.headers.get("User-Agent", ""),
                                 "headers": sorted(k.lower() for k in self.headers.keys())})
                name = self.path.split("?")[0].lstrip("/")
                f = feed.root / feed.mode / name if name == "latest.json" else feed.root / name
                if not f.is_file():
                    self.send_error(404)
                    return
                data = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/json" if name.endswith(".json") else "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def feed_requests(self) -> list[dict]:
        return [r for r in self.log if r["path"].split("?")[0] == "/latest.json"]


def ps(cmd: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=120)
    return (r.stdout or "").strip()


def file_version(p: Path) -> str:
    """MAJOR.MINOR.PATCH of the exe (Windows may add a fourth part)."""
    v = ps(f"(Get-Item '{p}').VersionInfo.ProductVersion")
    return ".".join(v.split(".")[:3]) if v else ""


def installed_version() -> str:
    return ps("(Get-ItemProperty 'HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\PipeStory' -ErrorAction SilentlyContinue).DisplayVersion")


def collector_running() -> bool:
    return subprocess.run([str(COLLECTOR), "status"], capture_output=True).returncode == 0


def firewall_rule() -> str:
    return ps("$r = Get-NetFirewallRule -DisplayName 'PipeStory phone companion' -ErrorAction SilentlyContinue; "
              "if ($r) { $a = $r | Get-NetFirewallApplicationFilter; \"$($r.Enabled)|$($r.Direction)|$($a.Program)\" }")


def desktop_shot(path: Path) -> None:
    """The whole screen (after the restart the new app has no debugging port)."""
    try:
        from PIL import ImageGrab

        ImageGrab.grab(all_screens=True).save(path)
    except Exception as e:  # noqa: BLE001
        print(f"  (desktop screenshot failed: {e})")


class Run:
    def __init__(self, a):
        self.a = a
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.steps: list[dict] = []
        self.ui: UiTest | None = None

    def ok(self, cond, what: str) -> str:
        if not cond:
            raise AssertionError(what)
        print(f"  ok: {what}", flush=True)
        return what

    def step(self, name: str, asserted: list[str], shot: bool = True) -> None:
        if shot and self.ui:
            self.ui.shot(name)
        self.steps.append({"step": name, "asserted": asserted})

    def settings_app(self) -> None:
        """Settings › App (works from any page, also the empty home without an h1)."""
        ui = self.ui
        if not ui.css('[data-stab="app"]'):
            ui.nav("settings")
        ui.click(ui.one('[data-stab="app"]', 30))
        ui.wait(lambda: ui.one('[data-stab="app"]').get_attribute("aria-selected") == "true", 10, "the App tab")

    def wait_for(self, fn, timeout: float, what: str, every: float = 1.0):
        end = time.time() + timeout
        while time.time() < end:
            v = fn()
            if v:
                return v
            time.sleep(every)
        raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}")

    def main(self) -> None:
        a = self.a
        feed = Feed(Path(a.feed_dir), a.port)
        new_version = json.loads((Path(a.feed_dir) / "good" / "latest.json").read_text(encoding="utf-8"))["version"]

        # --- the old version, installed and set up like an owner's PC
        subprocess.run(["taskkill", "/F", "/IM", "pipestory-app.exe"], capture_output=True)
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(DATA)], capture_output=True)
        r = subprocess.run([a.old, "/S"], timeout=600)
        self.ok(r.returncode == 0, f"old installer exit {r.returncode}")
        old_version = file_version(APP)
        self.ok(old_version and old_version != new_version, f"old version {old_version} installed (feed offers {new_version})")
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "pipestory.toml").write_text('[profile]\nrole = "data engineer"\n\n[llm]\nprovider = "fake"\n\n[notify]\ntoast = false\n\n'
                                              '[app]\nautostart = true\nmorning_time = "08:30"\n\n[language]\napp = "en"\nstories = "same"\n', encoding="utf-8")
        (DATA / "app_state.json").write_text('{"collector": "on"}', encoding="utf-8")
        (DATA / "updates.json").write_text('{"auto": false}', encoding="utf-8")
        (DATA / "keep-me.txt").write_text("journal", encoding="utf-8")

        os.environ["PIPESTORY_UPDATE_FEED"] = f"http://127.0.0.1:{a.port}/latest.json"
        os.environ["PIPESTORY_NO_TOAST"] = "1"
        self.ui = ui = UiTest(str(APP), self.out, "", a.edgedriver, a.attach_port)
        ui.one('[data-testid="feed-card"], [data-testid="no-episodes"]', 90)
        run_value = self.wait_for(lambda: reg_value(RUN_KEY, "PipeStory"), 60, "the autostart Run value")
        self.wait_for(task_xml, 60, f"the scheduled task {TASK}")
        self.wait_for(collector_running, 60, "the collector")
        fw = firewall_rule()
        self.ok(fw.startswith("True|Inbound|"), f"firewall rule present ({fw})")

        # 1. automatic checks off: nothing is fetched (the first check would run after 60 s)
        self.settings_app()
        ui.one('[data-testid="updates"]')
        ui.d.execute_script("document.querySelector('[data-testid=updates]').scrollIntoView({block: 'start'})")
        time.sleep(75)
        self.step("updates-off-no-request", [self.ok(not feed.log, f"no request with automatic checks off ({len(feed.log)} requests)"),
                                             self.ok(ui.css('[data-testid="update-off"]'), "the Settings say no update requests are made")])

        # 2. switched on: one GET of latest.json -> the banner (first: a package signed with another key)
        feed.mode = "bad"
        ui.click(ui.one("#u-auto"))
        self.wait_for(feed.feed_requests, 60, "the update check")
        req = feed.feed_requests()[0]
        banner = ui.one('[data-testid="update-banner"]', 60)
        self.step("banner", [self.ok(req["path"] == "/latest.json", f"the request is only {req['path']} (no query)"),
                             self.ok("cookie" not in req["headers"] and "authorization" not in req["headers"], f"no cookies or credentials ({req['headers']})"),
                             self.ok(f"PipeStory {new_version} is ready" in banner.text, "banner: PipeStory <new> is ready"),
                             self.ok("Install & restart" in banner.text and "Later" in banner.text, "Install & restart · Later")])
        ui.click(ui.one('[data-action="update-notes"]'))
        notes = ui.one('[data-testid="update-notes"]')
        # the first bold headline of the notes the feed carries (the CI job writes sample notes when the repo
        # has no docs/releases/v<ver>-preview.*: release notes are made at release time now)
        md = json.loads((Path(a.feed_dir) / "good" / "latest.json").read_text(encoding="utf-8"))["notes"]
        headline = re.search(r"\*\*(.+?)\*\*", md).group(1).rstrip(".")
        self.step("banner-whats-new", [self.ok(headline in notes.text, f"What's new shows the release notes ({headline!r})"),
                                       self.ok("*" not in notes.text and "*" not in banner.text, "no Markdown asterisks shown"),
                                       self.ok(ui.css('[data-testid="update-notes"] li b'), "bold rendered as bold")])
        ui.d.execute_script("document.querySelector('[data-testid=updates]').scrollIntoView({block: 'start'})")
        self.step("settings-updates-available", [self.ok(f"PipeStory {new_version} is ready" in ui.text('[data-testid="update-result"]'), "Settings › App › Updates shows it"),
                                                 self.ok("*" not in ui.text('[data-testid="update-result"]'), "no Markdown asterisks in Settings")])

        # 3. bad signature: refused, nothing changes
        ui.d.execute_script("window.scrollTo(0, 0)")
        ui.click(ui.one('[data-action="update-install"]'))
        err = ui.wait(lambda: (ui.css('[data-testid="update-banner"] [data-testid="update-error"]') or [None])[0], 180, "the refusal")
        self.step("bad-signature-refused", [self.ok("not signed with PipeStory's key" in err.text, f"clear message ({err.text[:80]})"),
                                            self.ok(app_processes(), "the app keeps running"),
                                            self.ok(file_version(APP) == old_version, "still the old version")])
        self.wait_for(collector_running, 30, "the collector (not stopped for a refused update)")

        # Indonesian: the same states in the other language
        sel = ui.one("#l-app")
        ui.d.execute_script("arguments[0].value = 'id'; arguments[0].dispatchEvent(new Event('change', {bubbles: true}));", sel)
        ui.wait(lambda: "Pembaruan" in ui.text('[data-testid="updates"] h2'), 30, "Settings in Indonesian")
        ui.d.execute_script("document.querySelector('[data-testid=updates]').scrollIntoView({block: 'start'})")
        self.step("id-settings-updates", [self.ok("Cek pembaruan otomatis" in ui.text('[data-testid="updates"]'), "ID: Cek pembaruan otomatis")])
        ui.d.execute_script("window.scrollTo(0, 0)")
        self.step("id-banner", [self.ok(f"PipeStory {new_version} sudah siap" in ui.text('[data-testid="update-banner"]'), "ID: banner")])

        # 4. Install & restart from Settings › App (the page it must come back to)
        feed.mode = "good"
        # the settings as they are when the update starts (the language switch above rewrote them)
        time.sleep(2)
        toml_before = (DATA / "pipestory.toml").read_bytes()
        old_pids = set(app_processes())
        ui.d.execute_script("document.querySelector('[data-testid=updates]').scrollIntoView({block: 'start'})")
        ui.click(ui.one('[data-action="update-install-settings"]'))
        try:
            ui.wait(lambda: ui.css('[data-testid="update-banner"] .msg') and "Pasang" not in ui.text('[data-testid="update-banner"] .msg'), 60, "progress")
            ui.shot("id-installing")
        except Exception:  # noqa: BLE001 - the app may already be gone
            pass
        self.wait_for(lambda: not (set(app_processes()) & old_pids), 300, "the old app to exit for the installer")
        self.wait_for(lambda: installed_version() == new_version and file_version(APP) == new_version, 600, f"version {new_version} installed", 3)
        new_pid = self.wait_for(lambda: app_processes(), 180, "the updated app to start again", 2)
        log = DATA / "logs" / "app.log"
        self.wait_for(lambda: f"app {new_version} started" in log.read_text(encoding="utf-8", errors="replace"), 120, "the new version's start in app.log")
        self.wait_for(lambda: "update: reopened settings:app" in log.read_text(encoding="utf-8", errors="replace"), 120, "the same page reopened")
        time.sleep(5)
        desktop_shot(self.out / f"{ui.n + 1:02d}-after-update-desktop.png")
        ui.n += 1

        # 5. what must survive an update
        checks = [
            self.ok(new_pid, f"PipeStory {new_version} runs (pid {new_pid})"),
            self.ok((DATA / "keep-me.txt").read_text(encoding="utf-8") == "journal", "the data folder is untouched"),
            self.ok((DATA / "pipestory.toml").read_bytes() == toml_before, "pipestory.toml unchanged"),
            self.ok(reg_value(RUN_KEY, "PipeStory") == run_value, f"autostart Run value kept ({run_value})"),
            self.ok(task_xml(), f"scheduled task {TASK} kept"),
            self.ok(firewall_rule().startswith("True|Inbound|"), f"firewall rule present ({firewall_rule()})"),
            self.ok(self.wait_for(collector_running, 90, "the collector running again"), "the collector runs again"),
            self.ok(json.loads((DATA / "updates.json").read_text(encoding="utf-8")).get("resume") is None, "the resume page was used once"),
            self.ok({r["path"].split("?")[0] for r in feed.log} <= {"/latest.json", "/PipeStory-setup.exe"}, f"only the feed and the package were requested ({len(feed.log)} requests)"),
        ]
        self.step("after-update", checks, shot=False)
        (self.out / "feed-requests.json").write_text(json.dumps(feed.log, indent=1), encoding="utf-8")


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True, help="the old installer (test updater key)")
    ap.add_argument("--feed-dir", required=True, help="good/latest.json, bad/latest.json, PipeStory-setup.exe")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--attach-port", type=int, default=9224)
    ap.add_argument("--edgedriver", default=os.environ.get("EDGEDRIVER", ""))
    ap.add_argument("--out", default="update-screenshots")
    r = Run(ap.parse_args())
    code = 0
    try:
        r.main()
        print("UPDATE E2E PASSED", flush=True)
    except Exception as e:  # noqa: BLE001
        code = 1
        traceback.print_exc()
        print(f"UPDATE E2E FAILED: {type(e).__name__}: {e}", flush=True)
        try:
            if r.ui:
                r.ui.shot("FAILED")
            desktop_shot(r.out / "FAILED-desktop.png")
        except Exception:  # noqa: BLE001
            pass
    finally:
        (r.out / "steps.json").write_text(json.dumps(r.steps, indent=1), encoding="utf-8")
        if r.ui:
            (r.out / "console-errors.json").write_text(json.dumps(r.ui.errors, indent=1), encoding="utf-8")
            try:
                r.ui.d.quit()
            except Exception:  # noqa: BLE001
                pass
        try:
            log = (DATA / "logs" / "app.log").read_text(encoding="utf-8", errors="replace")
            (r.out / "app.log").write_text(log, encoding="utf-8")
        except OSError:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
