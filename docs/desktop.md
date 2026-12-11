# Desktop notifications (companion app)

ERPNext alerts appear as native Windows, macOS or Ubuntu notifications even when every browser window is closed. Two parts:

- **This Frappe app** decides what is sent, stores a per-user feed, and pairs computers.
- **The companion app** (`desktop/`, built with Tauri) runs in the tray. It checks the feed every 15 seconds and shows the pop-ups.

The bell and Browser Push keep working as before and are configured separately.

## Admin setup

One command, safe to run again:

```bash
bench --site <site> setup-desktop-notifications                     # enables it, adds Purchase Order = On, links the latest installers
bench --site <site> setup-desktop-notifications --rule "Material Request" --rule "Leave Application"
bench --site <site> setup-desktop-notifications --downloads https://files.example.com/erp-desktop   # your own installer host
```

The command only adds what is missing. It never switches an existing *Off* rule back on and never replaces download links you have already set. Add `--show-details` to show record titles in pop-ups, or `--generic-popups` to switch that off again.

Or set it up by hand:

1. Open **Notification Alert Settings** → **Desktop App** tab, tick **Enable Desktop App**, and leave **Default Delivery** on *Only enabled rules*.
2. Add one rule to start, for example *DocType = Purchase Order, Mode = On*. Rules work like Browser Push rules. *Off* always wins, and an *Event* rule matches a `notify()` event key.
3. Fill in the download links for each OS after you publish an installer.
4. Optional: tick **Show Notification Details in Pop-ups**. When it's off, pop-ups (and lock screens) show only the generic title and message. The app's own inbox shows the record title after an access check.

**Desktop App → Check Delivery for a User** on the settings form tells you which case applies: the site switch is off, a rule doesn't allow the alert, the user has no computer connected, or a computer has stopped checking in. It also lists the user's last 10 desktop alerts and whether each was received.

## Staff setup

1. In ERPNext, open **Desktop Notifications** (`/app/desktop-notifications`). System Managers also find the same panel under **Notification Alert Settings → Desktop App → This Computer**. Click **Download for my OS** and install.
2. Open the app once, then click **Connect this computer** in ERPNext. The app opens and asks *Connect this computer to <site>?* Click **Connect**.
3. A *connected* notification confirms it works. The app then offers **Start at login**.

If the browser can't open the app, the page shows the site and an 8-character code. Enter them in the app under **Enter code instead**.

Closing the window leaves the app running in the tray. **Quit** is in the tray menu.

## What gets delivered

A `Notification Log` row (any standard ERPNext alert) or a `notify(..., channels=(..., "desktop"))` call creates one **Desktop Alert** only if all of the following hold:

- desktop notifications are enabled for the site
- a rule allows the DocType or event
- the user has at least one connected computer
- the user can read the linked record

The row is written in the same transaction as the Notification Log, so a rollback removes it.

When the app fetches the alert, the server checks the rule and the user's read access again. Alerts older than 6 hours when fetched (for example after a week away) go to the inbox without a pop-up.

### Status

| What you see | Meaning |
|---|---|
| No Desktop Alert row | Disabled, no matching rule, no connected computer, or no access |
| Row with no **Received On** | Queued: ERPNext saved it, but no computer has fetched it yet |
| **Received On** set | A companion fetched it. This does not mean the person saw it |
| Device **Last Check-in** older than 2 minutes | The app is closed, or the computer is asleep or offline. Alerts wait and arrive when it reconnects |

### One pop-up, not two

If a user has both Browser Notifications and a connected computer, the Desktop Notifications page asks which should pop up:

- **Desktop** (default): Browser Push is skipped whenever the desktop feed takes the alert.
- **Browser**: Browser Push pops up, and the desktop copy goes to the app's inbox only.
- **Both**: both pop up.

## Pairing and tokens

- **Connect this computer** creates a one-use 8-character code that expires after 5 minutes. It is tied to the Desk session that created it, so logging out before the app claims it cancels it.
- The browser hands the code to the app through an `erpnext-alerts://pair?site=…&code=…` link. The app always asks for confirmation, because any web page could fire such a link.
- When the app claims the code, the server returns a random device token exactly once. The server stores only its SHA-256 hash.
- The app keeps the token in the OS credential store: Keychain, Windows Credential Manager, or Secret Service/GNOME Keyring. It sends the token in the `X-NFA-Device-Token` header. The `Authorization` header is not used because Frappe would read it as OAuth.
- A device token can only read that user's desktop feed, mark it received, and disconnect its own device. It cannot use the rest of ERPNext.
- Clicking a notification opens the record in the browser under the user's normal login and permissions. The app only opens `/app/...` URLs on the connected site.
- To revoke a computer, the user clicks **Disconnect** on the Desktop Notifications page, or an admin deletes the **Desktop Device** row. That device gets 401 on its next check and shows *disconnected*. The user's other computers keep working.
- Each user can connect up to 8 computers. Pairing codes allow 20 claim attempts per IP every 10 minutes.

## Device API (used by the companion)

All endpoints are `POST /api/method/frappe_notification_alerts.desktop.<name>` and take the `X-NFA-Device-Token` header, except `claim`.

| Method | Purpose |
|---|---|
| `claim(code, device_name, platform, app_version)` | Exchange a pairing code for `{token, device, user, cursor, poll_seconds}` |
| `poll(after, app_version)` | Alerts with id > `after`, plus `cursor`, `more` and `poll_seconds`. Sending `after=N` also confirms receipt of everything up to N |
| `recent(limit)` | Recent alerts to fill the inbox, never popped up |
| `disconnect()` | Remove this device |

Each alert carries `notification` (the pop-up text, generic unless enabled), `inbox` (title and record after the access check), `url` (site-relative `/app/...`) and `popup`.

## Retention

A daily job deletes Desktop Alerts older than **Keep Desktop Alerts For** (default 30 days). The bell's Notification Log is untouched.

## Companion app

Building, platform notes and the manual test checklist: [`desktop/README.md`](../desktop/README.md).
