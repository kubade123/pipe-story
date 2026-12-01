# Releasing and auto-update

From desktop **0.10.0** and Android companion **0.9.0** on, PipeStory updates itself:
the apps read an update feed from GitHub Releases and install a new version when the
owner says so. A release is one tag; the `release` workflow builds, signs and publishes
the release *and* its feed.

> Older builds (desktop up to 0.9.1, Android up to 0.8.0) have no updater. Install
> desktop 0.10.0 and Android 0.9.0 by hand once; later versions arrive in the apps.

## 1. Make a release

1. Bump every version file with one command (tauri.conf.json, Cargo.toml + Cargo.lock,
   package.json + package-lock.json, pyproject.toml, `pipestory.__version__`; Android:
   versionCode too):

   ```sh
   python3 tools/bump_version.py desktop 0.10.1     # or: android 0.9.1
   python3 tools/bump_version.py check              # every file of a product agrees
   ```

   Versions are plain `MAJOR.MINOR.PATCH` (no `-preview`): the channel is where a release is
   published, not part of its version. Android versionCode = major·10000 + minor·100 + patch.
2. Write the release notes, English and Indonesian, as short Markdown lists (they are shown
   in the apps' "What's new" and become the release page):
   `docs/releases/<tag>.en.md` and `docs/releases/<tag>.id.md`, first line `# <release title>`.
3. Merge the pull request (CI green), then tag the commit and push the tag:

   | Tag | Product | Channel |
   |---|---|---|
   | `v0.10.1-preview` | desktop (Windows) | preview |
   | `v0.10.1` | desktop | stable |
   | `v0.9.1-android-preview` | Android companion | preview |
   | `v0.9.1-android` | Android companion | stable |

   ```sh
   git tag v0.10.1-preview <commit> && git push origin v0.10.1-preview
   ```

The `release` workflow (`.github/workflows/release.yml`) then:

- refuses a tag that differs from the version in the files (`tools/bump_version.py check-tag`)
  or has no notes; this is the check that would have caught 0.9.1 saying 0.9.0;
- desktop: builds the collector, `pipestory.exe` (one-folder, `tools/ci/pyinstaller.ps1`) and the NSIS installer, checks that the app
  and the CLI report the tag's version, signs `PipeStory-setup.exe` with the updater key
  (bound to the version: `tauri signer sign --app-version`), and checks the signature against
  the public key in `app/src-tauri/tauri.conf.json` (`tools/verify_updater_sig.py`);
- Android: builds the release APK with the release keystore, checks versionCode/versionName,
  the signing certificate and 16 KB alignment;
- publishes the GitHub release (pre-release on the preview channel) with the assets, the
  `.sig` and `SHA256SUMS`;
- writes the feed (`tools/release_feed.py`) to the channel's feed release and downloads
  everything again to compare SHA-256.

## 2. Feeds

One GitHub release per channel holds only the feed files (it is not a download):

| Channel | Desktop | Android |
|---|---|---|
| preview | `releases/download/updates-preview/latest.json` | `releases/download/updates-preview/android-latest.json` |
| stable | `releases/download/updates-stable/latest.json` | `releases/download/updates-stable/android-latest.json` |

(all under `https://github.com/kubade123/pipe-story/`). A stable release is also written to
the preview feed unless preview already offers something newer. Preview is the default
channel for now (the owner tests previews); Settings › App › Updates switches it.

`latest.json` is Tauri's static format plus `notes_id` and `release_url`:
`{version, notes, notes_id, pub_date, release_url, platforms: {"windows-x86_64": {url, signature}, "windows-x86_64-nsis": {…}}}`.
`android-latest.json`: `{version, versionCode, url, sha256, size, signer_sha256, package, min_sdk, notes, notes_id, pub_date, release_url}`.

## 3. What the apps do

**Desktop** (`app/src-tauri/src/updates.rs`, Settings › App › Updates):
- *Check for updates automatically* (default on): a minute after start, then daily. Off = no
  update request at all; *Check now* still works. Settings live in `updates.json` in the data
  folder, not in pipestory.toml.
- Privacy: the request is a plain GET of the feed file (no version, id or settings in the
  URL, no cookies); GitHub sees an ordinary download.
- A newer version (never an older or equal one) shows a quiet (silent) Windows notification,
  a bell entry and the banner *PipeStory x.y.z is ready — What's new · Install & restart · Later*.
- *Install & restart*: downloads, checks the signature (the public key is compiled in;
  `requireSignedVersion`), waits for an episode that is being built, stops the collector
  cleanly, runs the installer in passive mode with `/UPDATE`, and the new version starts on
  the page that was open. In update mode the installer does not run the old uninstaller:
  the data folder, the autostart Run value, the *PipeStory Morning* task and the toast
  registration are kept; the firewall rule is written again by the install hook. The
  collector starts again if it was on.
- A package that is not signed with PipeStory's key is refused with a message; nothing changes.
- The installer is per-machine, so Windows asks for administrator permission (UAC) once per update.

**Android** (`Updater.kt`, Settings › Updates and a banner on every screen):
- checks when the app opens (at most every 6 h) and once a day in WorkManager (battery not
  low); a notification when a new version appears (if notifications are allowed);
- *Download & install* shows progress, then: SHA-256 equals the feed's, it is
  `app.pipestory.companion` with a higher versionCode, and its signing certificate equals the
  installed app's (and the feed's `signer_sha256`). Only then PackageInstaller gets it and
  Android asks the user to confirm. The first time, Android asks to allow *Install unknown
  apps* for PipeStory; the app explains the step and opens the right settings page.

## 4. Keys

| Key | Where | Used for |
|---|---|---|
| Updater key (minisign, password-protected) | GitHub secrets `TAURI_SIGNING_PRIVATE_KEY`, `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`; owner backup outside the repo | signing the desktop update package |
| Updater public key | `app/src-tauri/tauri.conf.json` › `plugins.updater.pubkey` | the app checks every package against it |
| Android release keystore | secrets `ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_PASSWORD` | signing the APK; Android only updates an app with the same certificate |

The private keys are never committed and never printed. CI tests use keys made in the job.
The updater signature is **not** Windows code signing (SmartScreen may still warn on the first
manual install).

### Rotating the updater key

Installed apps trust only the public key they were built with, so a new key has to reach them
through a release signed with the **old** key:

1. Generate a new pair: `npx tauri signer generate -w ~/.config/pipestory/updater-new.key`
   (a strong password; keep the backup with mode 600).
2. Put the **new public key** into `tauri.conf.json`, bump the version and release it as
   usual — signed with the **old** private key (still in the secrets). Every app that installs
   this release now trusts the new key.
3. Replace the secrets with the new private key and password:
   `gh secret set TAURI_SIGNING_PRIVATE_KEY < updater-new.key` and
   `gh secret set TAURI_SIGNING_PRIVATE_KEY_PASSWORD < updater-new.key.password`.
4. From the next release on, packages are signed with the new key. Keep the old key until
   most installs have taken the rotation release; owners who skipped it reinstall by hand once.

If the private key leaks: rotate immediately as above (the leaked key can only sign packages
for apps still trusting it), and say so in the release notes.

If the key is lost: the apps cannot be updated automatically any more; release a version with a
new public key and ask owners to install it by hand once.

### Android signing key

Never change it: Android refuses an update signed with another certificate (and the app refuses
it before that). Losing it means owners must uninstall and reinstall (pairing is lost).

## 5. Tests

- `tools/tests/test_release_tools.py` (CI linux): the version script, tags, feed formats.
- `app/src-tauri/src/updates.rs` unit tests (CI windows): version compare (no downgrades),
  feed URL per channel, settings, daily schedule, "Later", notes per language.
- `UpdaterTest.kt` (CI android): feed parsing, version compare, the APK verdict.
- CI **windows update e2e** (`tools/update-e2e/update_test.py`): an old build with a test key
  updates itself from a local feed: no request when automatic checks are off; the banner;
  a package signed with another key is refused; Install & restart; afterwards the new version
  runs on the same page and the data folder, autostart, morning task, firewall rule and the
  collector are all still there.
- CI **android update e2e** (`tools/android-e2e/update_test.py`): the old APK, a local feed;
  a wrong SHA-256 and an APK signed with another key are refused; the Install unknown apps
  step; Android's confirmation; the new versionCode is installed.
- Screenshots of every state in English and Indonesian: `ui-screenshots-web` (all states),
  `update-screenshots` (Windows), `android-update-screenshots` (emulator).
