# Intercontinental School app — Android & iPhone

This folder is the school portal's mobile app for the **Google Play Store** and the **Apple App Store**.

## How updates work (read this first)

The app is a native shell that opens the live portal at
`https://intercontinentalschools.com.ng/app/`. Every page, new feature and fix
comes from the website, so:

| You change… | Do users need to update the app? |
|---|---|
| Any Django view, template, model, CSS, JavaScript, new module or feature | **No.** It shows in the app on the next page load, the moment you run `deploy/update.sh` |
| `static/js/app-bridge.js` (how the app uses push, downloads, printing, back button) | **No.** It is served by the website too |
| Push notification wording, who gets notified | **No.** That is Django (`mobileapp/push.py`) |
| The app icon, app name, splash screen, a new native plugin, Capacitor version | Yes. Build a new version and upload it to the stores (rare) |

When you do release a new native build and want everyone on it, raise
`APP_MIN_VERSION` in `.env`. Older apps then show a "Please update" screen
with a link to the store.

## What the app does beyond the website

- **Push notifications.** Every notice that rings the bell on the portal
  (results, absences, gate scans, fees, messages, announcements) also reaches
  the phone of everyone allowed to see it, using the bell's own rules. Tapping
  one opens that page in the app.
- **Stays signed in** for `APP_SESSION_DAYS` (14) days of inactivity. In a
  browser, sign-in still ends when the browser closes, as before.
- **Opening screen** (`/app/`): Parent, Student and Staff sign-in, plus Apply for
  admission. Signed-in people go straight to their dashboard.
- **Downloads.** On Android, result sheets, receipts and Excel exports go to the
  Downloads folder. On iPhone they open the share sheet (Save to Files,
  WhatsApp, Print…).
- **Print buttons** work (phone print dialog / Save as PDF).
- **Camera, microphone and location** for photo uploads, the ID-card scanner,
  voice feedback and staff clock-in. The phone asks the person first.
- **Android back button** goes back a page. **iPhone**: swipe from the left edge.
- **Offline screen** with a Try again button.
- **Paystack** fee payments stay inside the app. Other websites open in the
  phone's browser.

---

## 1. Put the Django changes live

On the server, after pulling this code:

```bash
cd /srv/intercontinental/app
../venv/bin/python manage.py migrate        # adds the mobileapp table
../venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart intercontinental
```

Add the new settings from `.env.example` to `.env` (the defaults are fine to
start with). Then open `https://intercontinentalschools.com.ng/app/` in a
browser to see the app's opening screen.

## 2. Firebase (push notifications for both phones)

1. Go to <https://console.firebase.google.com> → **Add project** (e.g. "Intercontinental School App").
2. **Add app → Android**. Package name: `ng.com.intercontinentalschools.portal`.
   Download **google-services.json** and put it in `mobile/android/app/`.
3. **Add app → iOS**. Bundle ID: `ng.com.intercontinentalschools.portal`.
   Download **GoogleService-Info.plist** and put it in `mobile/ios/App/App/`.
   In Xcode, drag it into the App folder ("Copy items if needed", target App ticked).
4. **iPhone push key**: in Apple Developer → Certificates, IDs & Profiles → **Keys** → `+`,
   tick *Apple Push Notifications service (APNs)*, download the `.p8` file. In Firebase →
   Project settings → **Cloud Messaging** → Apple app configuration → upload it with the
   Key ID and your Team ID.
5. **Server key for Django**: Firebase → Project settings → **Service accounts** →
   *Generate new private key*. Copy the JSON file to the server, outside the code folder:
   ```bash
   sudo mv firebase-*.json /srv/intercontinental/firebase-service-account.json
   sudo chown intercontinental: /srv/intercontinental/firebase-service-account.json
   sudo chmod 600 /srv/intercontinental/firebase-service-account.json
   ```
   and in `.env`:
   ```
   FCM_SERVICE_ACCOUNT_FILE=/srv/intercontinental/firebase-service-account.json
   ```
   Restart the site. Test it once you have signed in on a phone:
   ```bash
   ../venv/bin/python manage.py send_test_push <username>
   ```

## 3. Your computer

- **Node.js 22+** (<https://nodejs.org>)
- **Android Studio** (for Android, works on Windows/Mac/Linux)
- **A Mac with Xcode 26+** for iPhone builds. No Mac? Use a cloud build service
  such as Codemagic, Ionic Appflow or Capawesome Cloud, which build and upload
  iOS apps from this same folder.

```bash
cd mobile
npm install
npx cap sync
```

## 4. App icon and splash screen

The icon in `assets/` is made from the 256px crest on the website, so it is a
little soft. For a sharp icon, replace `assets/icon.png` (1024 × 1024) and
`assets/icon-foreground.png` (the crest alone on a transparent 1024 × 1024,
with space around it) with the school's high-resolution logo, then:

```bash
npm run assets
npx cap sync
```

## 5. Android → Google Play

1. `npm run android` opens the project in Android Studio. Wait for Gradle to finish.
2. Try it on a phone: plug it in (USB debugging on) and press ▶ Run.
3. Release build. The **upload key** already exists, outside this project, in
   `~/Documents/intercontinental-private/android-signing/` (`upload-keystore.jks` and
   `keystore.properties` with its password). **Back that folder up** (encrypted USB stick,
   password manager). Every new version must be signed with it. Copy
   `keystore.properties` into `mobile/android/` (git ignores it), then from a terminal:
   ```bash
   cd mobile/android
   export ANDROID_HOME=~/Android/Sdk JAVA_HOME=/opt/android-studio/jbr   # Android Studio's own Java
   ./gradlew bundleRelease      # → app/build/outputs/bundle/release/app-release.aab (for Play)
   ./gradlew assembleDebug      # → app/build/outputs/apk/debug/app-debug.apk (to try on a phone)
   ```
   On Linux the system Java may lack a compiler; Android Studio's `jbr` always has one.
4. <https://play.google.com/console> (one-off US$25 registration).
   - Register as an **Organization** if the school (or Techmiary Technology Concepts)
     has a D-U-N-S number. A **personal** account must first run a closed test with
     at least 12 testers for 14 days in a row before it can publish.
   - Create app → upload `android/app/build/outputs/bundle/release/app-release.aab`.
     Accept **Play App Signing** (Google keeps the final key; yours is only the upload key).
   - Fill in: privacy policy URL `https://intercontinentalschools.com.ng/privacy/`,
     Data safety (names, email, phone, photos, location; collected for app functionality;
     encrypted in transit), content rating, target audience (include under-13s only if
     pupils sign in themselves, which triggers the Families policy), screenshots.
   - Give Google a **demo login** under *App access* (a test parent account), or the
     review will fail.

For each later native release, raise `versionCode` and `versionName` in
`android/app/build.gradle`.

## 6. iPhone → App Store

1. Apple Developer Program, US$99/year (<https://developer.apple.com/programs/>).
   Enrol as an organization (needs a D-U-N-S number) so the store shows the school's
   or your company's name.
2. `npm run ios` opens Xcode. Select the **App** target:
   - *Signing & Capabilities*: choose your Team. Add **Push Notifications** and
     **Background Modes → Remote notifications** if Xcode does not show them already
     (`App.entitlements` is included).
   - *General*: Version `1.0.0`, Build `1`.
3. Run it on an iPhone to test. Then **Product → Archive → Distribute App → App Store Connect**.
4. <https://appstoreconnect.apple.com> → New app → fill in the description, privacy policy URL,
   App Privacy answers, screenshots (6.9" and 6.5" iPhone) and a **demo login** in
   *App Review Information*, then submit.

### iPhone without a Mac: GitHub Actions

`.github/workflows/ios.yml` builds the `.ipa` on a GitHub Mac, as the desktop app's
Mac build does. GitHub → **Actions → iPhone app → Run workflow**. The `.ipa` appears
under the run's *Artifacts* (`iphone-ipa`). Pushing a tag such as `ios-v1.0.1` runs it too.

- **No Apple secrets yet**: it makes `Intercontinental-School-1.0.0-unsigned.ipa`. This
  proves the app compiles for iPhones, but an iPhone will not install an unsigned app.
  To try it on your own iPhone, re-sign it with **Sideloadly** (Windows/Mac) or
  **AltStore** and a free Apple ID. That copy stops opening after 7 days and has no push.
  It is not for parents.
- **With an Apple Developer account** (US$99/year), do step 1 of the Codemagic list below
  (App ID with Push Notifications, and the app in App Store Connect). Then generate an
  App Store Connect API **team key** with **Admin** access and add these repository secrets
  (GitHub → Settings → Secrets and variables → Actions): `APPLE_TEAM_ID`, `ASC_KEY_ID`,
  `ASC_ISSUER_ID`, `ASC_KEY_P8` (the whole `.p8` text) and, for push,
  `GOOGLE_SERVICE_INFO_PLIST` (`base64 -w0 GoogleService-Info.plist`).
  The workflow then signs the app and sends it to **TestFlight**. No Mac and no registered
  iPhone are needed: `.github/scripts/ios-signing.mjs` asks Apple, through the API, for an
  Apple Distribution certificate and an App Store profile named `GitHub CI <id>`. It removes
  those from earlier builds once they are 2 hours old. (Apple only checks them at upload;
  apps already in TestFlight or on the App Store are not affected.) Testers install the app with
  Apple's TestFlight app; submit it for the App Store from App Store Connect.
  To test the key from a computer: `ASC_KEY_ID=… ASC_ISSUER_ID=… ASC_KEY_P8="$(cat AuthKey_….p8)"
  node .github/scripts/ios-signing.mjs check ng.com.intercontinentalschools.portal`.
- When it is on the App Store, put its link in `APP_IOS_URL` in the live `.env`. The
  home page's "Get the app" section then shows the iPhone button.

The build number is the run number. Raise `version` in `mobile/package.json` for a new
public version.

### iPhone without a Mac: Codemagic

`codemagic.yaml` (top of the repository) builds the iPhone app on Codemagic's Macs
and sends it to TestFlight. Free plan: 500 Mac build minutes a month (a build takes ~10).

1. Apple first: in <https://developer.apple.com/account/resources/identifiers> register
   the App ID `ng.com.intercontinentalschools.portal` with **Push Notifications** ticked.
   In App Store Connect → **Apps → +** create the app with that bundle ID.
2. App Store Connect → **Users and Access → Integrations → App Store Connect API** →
   generate a key with **App Manager** access. Download the `.p8` (only once) and note
   the Issuer ID and Key ID.
3. <https://codemagic.io> → sign up with GitHub → add the `intercontinental` repository.
4. Codemagic → **Team settings → Integrations → Developer Portal** → connect, paste the
   Issuer ID, Key ID and `.p8`, and name it exactly **Intercontinental App Store key**.
5. Codemagic → **Team settings → Code signing identities**: under *iOS certificates*
   **Generate certificate** (Apple Distribution), then under *iOS provisioning profiles*
   **Fetch profiles** for the bundle ID (App Store type).
6. For push: app settings → **Environment variables** → group **firebase**, variable
   `GOOGLE_SERVICE_INFO_PLIST` = the output of `base64 -w0 GoogleService-Info.plist`
   (tick *Secret*). Without it the app builds, but without push.
7. **Start new build** → workflow *iPhone app → TestFlight / App Store*. When it finishes,
   the build is in App Store Connect → TestFlight. Test it on an iPhone, then submit it
   from the app's page (step 4 above).

The build number goes up by itself on every Codemagic build. Raise `MARKETING_VERSION`
(1.0 → 1.1) in Xcode or `project.pbxproj` for a new public version.

### Getting through Apple's review

Apple turns down apps that are "just a website" (guideline 4.2). This app
does more than a browser would: push notifications, staying signed in,
native downloads and sharing, printing, camera and location prompts, and an
app opening screen. Say so in the review notes, e.g.:

> This is the official app of Intercontinental School Kano for parents, students and
> staff. Accounts are created by the school. It sends push notifications for results,
> attendance, gate arrivals and fees, keeps users signed in, saves and shares result
> sheets and receipts, prints reports and uses the camera for uploads. Demo parent
> login: …

Fees are paid through Paystack for a real-world service (school fees), which
Apple allows outside in-app purchase.

## 7. Day to day

- **New features or fixes**: deploy the website as usual. Done. The app updates itself.
- **See who has the app**: Django admin → *Mobile app → App devices*.
- **Turn push off**: blank `FCM_SERVICE_ACCOUNT_FILE` and restart.
- **Force an update** after a new native release: set `APP_MIN_VERSION` and the store
  links `APP_ANDROID_URL` / `APP_IOS_URL` in `.env`.
- **Moving the portal to another domain**: change `server.url` and `allowNavigation` in
  `capacitor.config.json` and the `PORTAL` address in `www/offline.html`, then release
  a new native build. This is the one website change that does need a store update.

## Files

| Path | What it is |
|---|---|
| `capacitor.config.json` | App name, ID, the portal address, allowed sites, plugin settings |
| `www/offline.html` | Shown when there is no internet |
| `android/…/MainActivity.java` | Downloads to the Downloads folder |
| `android/…/AppPrintPlugin.java`, `ios/App/App/MainViewController.swift` | Printing, iPhone swipe-back |
| `ios/App/App/AppDelegate.swift` | Push notification hooks |
| `assets/` | Icon and splash sources (`npm run assets`) |
| Django `mobileapp/` | Opening screen, device registration, push sending, app-only behaviour |
| Django `static/js/app-bridge.js` | Phone features, served by the website |
