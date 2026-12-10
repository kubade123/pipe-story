r"""Windows toast with the episode title (M2). Clicking it opens the episode in the
PipeStory app when the app is installed (it registers the `pipestory://` URL
scheme), otherwise the Markdown file. Shown through PowerShell's WinRT toast
API, so no extra dependency; any failure is logged and ignored.

Sender (M3): when the app is installed, its AppUserModelID `app.pipestory.desktop`
(set on the Start menu shortcut by the installer, and registered with the name
"PipeStory" under HKCU\Software\Classes\AppUserModelId by the app), so the toast
says "PipeStory", not "Windows PowerShell". A click on a running app hands the
link to it (single instance).

Disabled by `[notify] toast = false`, the PIPESTORY_NO_TOAST environment
variable, `--no-toast`, and on non-Windows systems."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from ..config import Paths

POWERSHELL_AUMID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
APP_AUMID = "app.pipestory.desktop"


def aumid_registered() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg  # noqa: PLC0415

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_AUMID}"):
            return True
    except (ImportError, OSError):
        return False


def sender(installed: bool, registered: bool) -> str:
    """The app's AUMID when the app is installed and registered, else PowerShell's."""
    return APP_AUMID if installed and registered else POWERSHELL_AUMID


def app_installed() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg  # noqa: PLC0415

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Classes\pipestory"):
                    return True
            except OSError:
                continue
    except ImportError:
        pass
    return False


def click_target(doc: dict, installed: bool) -> str:
    if installed:
        return f"pipestory://episode/{doc['story_date']}"
    return Path(doc["markdown_path"]).resolve().as_uri()


def toast_xml(doc: dict, target: str) -> str:
    from .. import i18n  # noqa: PLC0415 - the app language (PIPESTORY_LANG from the app)

    title = i18n.t("toast.episode", n=doc["episode_no"], title=doc["title"])
    return (
        f"<toast activationType=\"protocol\" launch={quoteattr(target)}>"
        "<visual><binding template=\"ToastGeneric\">"
        f"<text>{escape(title)}</text><text>{escape(doc.get('dek', ''))}</text>"
        "</binding></visual></toast>"
    )


def powershell_script(xml: str, aumid: str = POWERSHELL_AUMID) -> str:
    x = xml.replace("'", "''")
    return (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$x.LoadXml('{x}');"
        "$t = New-Object Windows.UI.Notifications.ToastNotification $x;"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{aumid}').Show($t)"
    )


def enabled(cfg) -> bool:
    if os.environ.get("PIPESTORY_NO_TOAST"):
        return False
    if (cfg.notify or {}).get("toast") is False:
        return False
    return sys.platform == "win32"


def failure_xml(d, target: str) -> str:
    from .. import i18n  # noqa: PLC0415

    return (
        f"<toast activationType=\"protocol\" launch={quoteattr(target)}>"
        "<visual><binding template=\"ToastGeneric\">"
        f"<text>{escape(i18n.t('toast.failed_title', date=d))}</text>"
        f"<text>{escape(i18n.t('toast.failed_body'))}</text>"
        "</binding></visual></toast>"
    )


def failure_toast(cfg, d, log=print) -> bool:
    if not enabled(cfg):
        return False
    installed = app_installed()
    return _show(failure_xml(d, "pipestory://health"), sender(installed, aumid_registered()), "pipestory://health", log)


def nudge_xml(target: str) -> str:
    from .. import i18n  # noqa: PLC0415

    return (
        f"<toast activationType=\"protocol\" launch={quoteattr(target)}>"
        "<visual><binding template=\"ToastGeneric\">"
        f"<text>{escape(i18n.t('toast.nudge'))}</text>"
        "</binding></visual></toast>"
    )


def nudge_toast(cfg, d, log=print, home=None) -> bool:
    """0.17 daily nudge: "Your story for today is ready"; a tap opens that day's episode."""
    if not enabled(cfg):
        return False
    installed = app_installed()
    target = f"pipestory://episode/{d}"
    if not installed and home:
        try:
            target = click_target(json.loads((Paths(Path(home)).episodes / f"{d}.json").read_text(encoding="utf-8")), False)
        except (OSError, ValueError, KeyError, TypeError):
            target = "pipestory://health"
    return _show(nudge_xml(target), sender(installed, aumid_registered()), target, log)


def episode_toast(cfg, doc: dict, log=print) -> bool:
    if not enabled(cfg):
        return False
    installed = app_installed()
    target = click_target(doc, installed)
    return _show(toast_xml(doc, target), sender(installed, aumid_registered()), target, log)


def _show(xml: str, aumid: str, target: str, log) -> bool:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", powershell_script(xml, aumid)],
            capture_output=True,
            timeout=20,
            creationflags=flags,
        )
        if r.returncode != 0:
            log(f"  toast not shown: {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
            return False
        log(f"  toast shown as {'PipeStory' if aumid == APP_AUMID else 'PowerShell'} (click opens {target})")
        return True
    except (OSError, subprocess.SubprocessError) as e:
        log(f"  toast not shown: {e}")
        return False
