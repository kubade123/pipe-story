# Try the PipeStory phone companion (Android preview)

This is a preview of the PipeStory app for Android phones. Your PC stays the brain: it
writes the episodes. The phone lets you **read** them, **add notes** (voice or text) and,
if you allow it, adds **how long you used each phone app** to the story.

Everything goes straight from the phone to your PC over your own Wi-Fi. No cloud, no account.

You need:

- an Android phone with Android 8 or newer,
- your Windows PC with PipeStory installed (the version from the same release or newer),
- the phone and the PC on the **same Wi-Fi** (home network, not a guest network).

## 1. Download the app on the phone

1. On the phone, open the release page:
   **https://github.com/kubade123/pipe-story/releases/tag/v0.5.1-android-preview**
2. Tap **PipeStory.apk** to download it.
3. (Optional, for the careful) The release page lists the file's SHA-256 checksum. An app such
   as "Hash Droid" can show the checksum of the downloaded file; the two must match.

## 2. Allow installing it ("unknown sources")

Android only installs apps from the Play Store unless you allow another source once:

1. Open the downloaded file (from the browser's download message, or **Files → Downloads → PipeStory.apk**).
2. Android says *"For your security, your phone is not allowed to install unknown apps from this source."*
   Tap **Settings**.
3. Turn on **Allow from this source** (the browser or Files app you used), then go back.
4. Tap **Install**. If Play Protect warns that it does not know the app, tap **More details → Install anyway**.
   (It does not know it because the preview is not on the Play Store.)

You can turn **Allow from this source** off again afterwards.

**Xiaomi / Redmi / Poco (HyperOS, MIUI):** these phones stop apps in the background unless you allow
it. For the 30-minute background sync: **Settings → Apps → Manage apps → PipeStory → Autostart** on,
and **Battery saver → No restrictions**. Without it, PipeStory still syncs whenever you open it.

## 3. Turn on "Phone companion" on the PC

1. On the PC, open PipeStory → **Settings**.
2. Scroll to **Phone companion** and tick **Let the PipeStory app on my Android phone sync with this PC**.
3. The installer already allowed PipeStory through Windows Firewall on **Private** networks. Under the QR code,
   **Phone reachability** shows whether a phone can get through; fix anything red with its button
   (for example, Windows treats your home Wi-Fi as *Public*: **Open network settings** → your Wi-Fi →
   **Private network**).
4. A **QR code** appears, with a line of text under it (the same code as text).

The code works once and for 10 minutes. If it expires, press **Pair a phone** to get a new one.

## 4. Pair the phone

1. On the phone, open **PipeStory**.
2. Tap **Scan the QR code**. The phone asks to use the camera: tap **While using the app**
   (the camera is used only for this).
3. Point the phone at the QR code on the PC screen.
4. On Android 17 and newer the phone may ask to let PipeStory find and connect to devices on your
   local network: allow it (that is how it reaches your PC).
5. The phone shows **Episodes**. On the PC, Settings now lists your phone under **Paired phones**.

No camera, or scanning does not work? Tap **Enter code instead** and type or paste the line of
text that is under the QR code on the PC.

## 5. Allow Usage Access (for phone time)

Phone time is optional. Without it you can still read episodes and send notes.

1. On the phone, the Episodes screen shows **Add your phone time to the story?** Tap **Open Usage Access**.
2. Android opens **Usage access** (sometimes called *Apps with usage access*). Tap **PipeStory**.
3. Turn on **Permit usage access** (or **Allow usage tracking**), then press Back.

PipeStory now sees which app was open and for how long, never what was inside it (no
messages, notifications, web pages or text). **Settings → What is collected** on the phone
lists it all. **Settings → Pause phone tracking** stops it; paused time is never read later.

## 6. Use it

- **Episodes**: each morning, after your PC writes the day's episode, pull it with **Refresh**.
  Episodes stay on the phone, so you can read them offline.
- **Note**: pick the day (today's story day by default; **Add a note to this episode** under an episode uses that episode's day), then **● Record** (the phone asks for the
  microphone the first time; it is on only while you record) or type a text note. Notes wait on
  the phone until it can reach the PC. The PC turns voice notes into text itself.
- **Sync**: shows when the phone last reached the PC and what is waiting. The phone also syncs
  by itself about every 30 minutes on Wi-Fi. **Sync now** does it immediately.
- **Settings**: pause phone tracking, Usage Access, optional notifications ("a new episode is
  ready"), the phone's name, and **Unpair from this PC**.

Your phone time appears in the next episode the PC builds: "on the phone" in the numbers at
the top, the phone's top apps, and the story itself (an evening of scrolling, a late night on
the phone after 23:00).

## 7. If something goes wrong

| What you see | What to do |
|---|---|
| *PC not reachable at … (timed out)* | The phone's connection never arrived. On the PC open Settings → Phone companion → **Phone reachability** and fix what is red (network must be **Private**; **Repair Windows Firewall**). Phone and PC on the same Wi-Fi, not a guest network; VPN off on the phone. Then **Try again**. Nothing is lost meanwhile. |
| *The PC's certificate changed* | You reinstalled PipeStory or reset its data on the PC. Pair again (step 4). Nothing was sent. |
| *This phone was unpaired on the PC* | Pair again (step 4). Notes waiting on the phone are kept and sent after pairing. |
| *This pairing code expired* / *Wrong pairing code* | On the PC press **Pair a phone** for a new code. |
| The PC's address changed (new router, the PC got a new address) | Pair again with a new code. |
| Settings on the PC shows an error about a public address | The PC is not on a private home/office network; the companion only works there. |

The PC writes what happened to `logs\sync.log` in its data folder (Settings → **Open data folder**).

## 8. Remove it

- On the phone: **Settings → Unpair from this PC**, then uninstall PipeStory like any app.
- On the PC: Settings → Phone companion → **Unpair** next to the phone, and untick the box.

---

## For developers

- Design: [ANDROID_COMPANION.md](ANDROID_COMPANION.md). Phone app: `mobile/` (Tauri v2, Svelte UI reusing
  `app/src/lib/Episode.svelte`, Kotlin plugin in `mobile/src-tauri/gen/android/app/src/main/java/app/pipestory/companion/`).
  PC side: `app/src-tauri/src/sync/` (in the desktop app) and `mobile/pc-sync` (`pipestory-sync`, the same code as a command).
- Build locally: JDK 17, Android SDK (platform 37, NDK 27.2), Rust targets `aarch64-linux-android x86_64-linux-android`, then
  `cd mobile && npm ci && npx tauri android build --debug --apk --target aarch64`.
- Without a PC app: `cargo run --manifest-path mobile/pc-sync/Cargo.toml -- serve --home <data folder>` prints a pairing code.
- CI (`.github/workflows/android.yml`): `sync` (cargo test of the sync service, phone UI tests), `apk` (debug and signed release APK,
  permission check, SHA-256), `emulator` (API 34: pairs with `pipestory-sync`, syncs a simulated phone evening and a text note,
  builds the day with the fake LLM, opens the episode on the phone, unpairs from the PC; screenshots of every screen in the
  artifact **`android-screenshots`**, with `steps.json` listing what was asserted on each).

### Signing key

The release APK is signed with a key made once for this project (RSA 4096, PKCS#12, alias `pipestory`). It is **not** in
the repository. CI gets it from three GitHub Actions secrets: `ANDROID_KEYSTORE_B64` (the keystore, base64),
`ANDROID_KEYSTORE_PASSWORD` and `ANDROID_KEY_PASSWORD`; the alias `pipestory` is in the workflow. The owner's copy is
`~/.config/pipestory/android-release.jks` with its passwords in `~/.config/pipestory/android-release.env` (both mode 600)
on the build machine; keep a backup of both somewhere safe (a password manager), because Android only installs an update
over an existing app if it is signed with the same key.

To rotate it (a new key means phones must uninstall the old app once, since Android refuses an update signed differently):

```sh
keytool -genkeypair -keystore new.jks -storetype PKCS12 -alias pipestory -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=PipeStory, O=PipeStory"
base64 -w0 new.jks | gh secret set ANDROID_KEYSTORE_B64 -R kubade123/pipe-story
gh secret set ANDROID_KEYSTORE_PASSWORD -R kubade123/pipe-story   # paste, never in a command line or a file in the repo
gh secret set ANDROID_KEY_PASSWORD -R kubade123/pipe-story
```

Then re-run the `android` workflow; `apk` prints the new certificate (`PipeStory.apk.cert.txt` in the artifact).
