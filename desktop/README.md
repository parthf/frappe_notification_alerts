# Notification Alerts — desktop companion

A small tray app built with Tauri 2. It shows ERPNext alerts from `frappe_notification_alerts` as native notifications, even when the browser is fully closed. For the server side, see [docs/desktop.md](../docs/desktop.md).

```
ui/                 window: status, inbox, connect/confirm, start-at-login (plain HTML/JS)
src-tauri/src/
  main.rs           app state, poller with backoff, commands, tray, pairing links
  api.rs            HTTP client (device token header, no redirects)
  site.rs           site address rules, which URLs may be opened, pairing-link parsing
  store.rs          cursor, already-shown IDs and inbox persisted across restarts
  secret.rs         token in the OS credential store (keyring)
  notify.rs         pop-ups (Linux: click opens the record)
```

## Build on Ubuntu

One command installs whatever is missing (system libraries, Rust, Tauri CLI) and starts the app. It is safe to run again:

```bash
./scripts/bootstrap.sh          # run the app against your ERPNext site
./scripts/bootstrap.sh mock     # run it against the mock site (no ERPNext)
./scripts/bootstrap.sh build    # produce the .deb and .AppImage installers
```

Staff never need any of this; they install the prebuilt installer. Manual equivalent of the one-time setup:

```bash
sudo apt install -y libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev \
  libxdo-dev libssl-dev build-essential curl file pkg-config
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
source "$HOME/.cargo/env"
```

Then, from this folder (or just `make dev` to use the mock site instead of ERPNext):

```bash
npm install
npm run dev             # runs the app; registers erpnext-alerts:// for this build
cargo test --manifest-path src-tauri/Cargo.toml   # unit tests
npm run build           # .deb and .AppImage in src-tauri/target/release/bundle/
```

## Without ERPNext: the mock site

`mock/server.mjs` is a dependency-free stand-in for an ERPNext site. It has the same endpoints and reply shapes as `desktop.py`, plus a page with **Connect this computer** and buttons to send a PO alert, a burst of 5 alerts, a 2-day-old alert (inbox only, no pop-up) or a test notification.

```bash
make dev        # mock site on http://localhost:8787 + the app; open the mock page and click Connect
make mock       # mock site only
make test       # mock contract test + Rust unit tests
```

The mock keeps everything in memory. Restarting it revokes every device, which is a quick way to test the *disconnected* state.

## Releases

Push a tag that matches the version in `src-tauri/tauri.conf.json`:

```bash
git tag desktop-v0.1.0 && git push origin desktop-v0.1.0
```

`.github/workflows/desktop-release.yml` then builds `.deb`/`.AppImage` (Ubuntu 22.04, so the build also runs on newer Ubuntu releases), NSIS/MSI (Windows) and a universal `.dmg` (macOS). It creates a draft release and publishes it only after every OS has built. Each build also uploads a stable-named copy (`Notification-Alerts-linux-amd64.deb`, `Notification-Alerts-windows-x64-setup.exe`, `Notification-Alerts-macos-universal.dmg`). These are the files that `bench setup-desktop-notifications` links from `.../releases/latest/download/`.

Signing uses repository secrets and is skipped when they are missing. The workflow runs only in the upstream repository, so forks never get signing credentials or publish releases:

- **macOS:** `APPLE_CERTIFICATE`, `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_ID`, `APPLE_PASSWORD`, `APPLE_TEAM_ID`. Unsigned builds are blocked by Gatekeeper, so staff would have to right-click → Open.
- **Windows:** `WINDOWS_CERTIFICATE` (base64 `.pfx`) and `WINDOWS_CERTIFICATE_PASSWORD`. Unsigned builds trigger a SmartScreen warning.

Not done yet: in-app auto-update (`tauri-plugin-updater` with a signing key pair). For now, staff install new versions over the old one.

## Behaviour

- **Checks** every 15 seconds, or at the server's `poll_seconds`. On network errors it retries after 15s, 30s, 60s and 120s, then every 5 minutes. **Check now** in the tray or window retries immediately.
- **No repeats:** before showing any pop-up, the app saves the cursor and the IDs already shown. A restart, a retried request or waking from sleep never shows the same alert twice. If the app crashes at exactly the wrong moment, it can miss a pop-up but not repeat one.
- **Catch-up:** after sleep or an outage, the app fetches what it missed, 50 at a time. Alerts older than 6 hours go to the inbox without a pop-up.
- **Revoked:** a 401 response clears the token and local state, and shows a *disconnected* notification.
- **Pairing links** always ask for confirmation, because any web page can open an `erpnext-alerts://` link. An `http://` site is accepted only for `localhost`, `*.local` or private IP addresses.
- **Clicks:** on Linux, clicking a pop-up opens the record. On Windows and macOS, pop-up clicks are not routed back reliably, so each inbox entry has **Open in ERPNext**.
- Closing the window leaves the app running in the tray. When started at login (`--background`), the app opens no window.

## Manual test: first milestone (Ubuntu)

1. On the site: in **Notification Alert Settings** → **Desktop App**, enable it with one rule, *DocType Purchase Order = On* (or run `bench --site <site> setup-desktop-notifications`).
2. `npm run dev`. In ERPNext, go to **Desktop Notifications** → **Connect this computer** → confirm in the app. A *connected* notification appears.
3. **Quit Chrome completely**: check that no `chrome` process is left in `ps`.
4. As another user, create a situation that notifies the approver about a PO. For example, assign the PO to them, or use a Notification with the System Notification channel. A pop-up appears within 15s. Clicking it opens the PO.
5. Suspend the laptop or turn off Wi-Fi, trigger two more PO alerts, then resume. Both arrive once. Restart the app: nothing repeats.
6. Click **Disconnect** next to this computer on the ERPNext page. Within 15s the app shows *disconnected*, and your other computers still receive alerts.
7. Trigger a Sales Order alert (no rule). Nothing pops up.
