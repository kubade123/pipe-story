# Google setup for Sync & backup and Calendar

PipeStory's relay ([RELAY.md](RELAY.md)) lives in your own Google Drive. For that, PipeStory needs
an OAuth client in a Google Cloud project that you own. You do this once, in about 10 minutes.
PipeStory asks for one Drive scope only: `drive.appdata` (its own hidden app folder; it cannot see
your other files). [Google Calendar](CALENDAR.md), if you turn it on, adds `calendar.readonly` to the
same project and the same sign-in.

## 1. Project and APIs

1. Open <https://console.cloud.google.com/>, sign in with the Google account whose Drive will hold
   the relay, and create a project (top bar › project picker › **New project**), e.g. `PipeStory`.
2. **APIs & Services › Library** › search **Google Drive API** › **Enable**.
3. For the calendar: the same, **Google Calendar API** › **Enable**.

## 2. OAuth consent screen

1. **APIs & Services › OAuth consent screen** (in the newer console: **Google Auth Platform ›
   Branding / Audience / Data access**).
2. User type **External**. App name `PipeStory`, your email as support and developer contact. Save.
3. **Data access › Add or remove scopes**: add `.../auth/drive.appdata`, plus `openid` and
   `.../auth/userinfo.email` (only to show which account is connected). For the calendar, also
   `.../auth/calendar.readonly`. Save.
   Google lists `calendar.readonly` as a **sensitive scope**: without Google's verification the
   sign-in page shows the "unverified app" notice (fine for your own account, see below).
4. **Audience › Test users**: add your own Google account (and anyone else who will sign in).

**Testing mode and the 7-day limit** (Calendar too). While the app's publishing status is **Testing**, Google
ends the sign-in after **7 days**: PipeStory then says "Google sign-in expired. Connect again" and
waits (nothing is lost; phones keep their data queued). To avoid reconnecting every week, set the
publishing status to **In production** (Audience › **Publish app**). For your own account you do
not need Google's verification; the sign-in page then shows an "unverified app" notice, which you
can pass with **Advanced › Go to PipeStory**.

## 3. Desktop client (the PC app)

1. **APIs & Services › Credentials › Create credentials › OAuth client ID**.
2. Application type **Desktop app**, name `PipeStory desktop`. **Create**.
3. Copy the **Client ID** (ends with `.apps.googleusercontent.com`) and the **Client secret**.
   For a desktop app the secret is not really secret (Google says so); PipeStory still stores yours
   with Windows protection and never logs it.

Then either:

* **Your own build / just you:** PipeStory › Settings › Phone › **Sync & backup › Advanced**: paste
  the client ID and secret › **Use my client**. Then **Connect Google account**.
* **Release builds:** add them as repository secrets `GOOGLE_OAUTH_CLIENT_ID` and
  `GOOGLE_OAUTH_CLIENT_SECRET` (GitHub › Settings › Secrets and variables › Actions). `release.yml`
  (and the FULL Windows CI job) pass them to `tauri build`; `build.rs` bakes them in with
  `option_env!`. Without them CI still passes, and Settings says "Google sign-in isn't set up in this
  build" until a client is pasted under Advanced.

The sign-in opens your browser, Google redirects back to `http://127.0.0.1:<random port>/` on this
PC (PKCE protects the code), and PipeStory keeps only the refresh token (Windows DPAPI) in
`<data folder>/google/account.json`. **Disconnect** revokes it at Google and deletes the file. You
can also remove access any time at <https://myaccount.google.com/permissions>.

## 4. Android client (the phone app)

The phone uses Google Play services' sign-in (AuthorizationClient). **No client id or secret is
built into the APK**: Google recognises the app by its package name and the SHA-1 of the
certificate that signed it. The client must be in the **same project** as the desktop client, or
the phone and the PC see different app folders.

1. **APIs & Services › Credentials › Create credentials › OAuth client ID**, application type
   **Android**, name `PipeStory phone`.
2. Package name: `app.pipestory.companion`.
3. SHA-1 certificate fingerprint of the **release** signing key, from either
   * the `PipeStory.apk.cert.txt` that the Android CI attaches to its APK artifact
     (`apksigner verify --print-certs`, the line `Signer #1 certificate SHA-1 digest`), or
   * `keytool -list -v -keystore <release.jks> -alias pipestory` on the machine that has the key.

   A debug build is signed with another key: add a second Android client with its SHA-1 if you
   test with debug APKs. **Create**. There is nothing to copy back.
4. The consent screen, the test users and the 7-day Testing limit (§2) apply to the phone too: the
   Sync screen then says "Google sign-in expired: connect Google Drive again", one tap fixes it.

On the phone: pair with the PC as usual, turn on **Sync & backup** on the PC, sync once on home
Wi-Fi (the phone gets the relay key over the paired connection, never by QR code or through
Google), then **Sync › Connect Google Drive** and pick the same Google account as the PC. The
phone gets only the hidden app folder of that Drive.
