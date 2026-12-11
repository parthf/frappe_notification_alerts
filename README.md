# Frappe Notification Alerts

Makes Frappe's standard notification bell impossible to miss: an animated bell, an
unread-count badge, a short sound on arrival, and a longer attention burst when you
log in with notifications already waiting.

It is a **standalone, generic app**. It reads Frappe's own `Notification Log` and
nothing else, so it covers *every* notification that reaches the standard bell —
system, assignment, mention, share, energy point, workflow, and anything raised by
any other installed app — without knowing anything about them.

No Frappe core file is modified.

Optional: [Enable browser Web Push or call the public notification API](docs/web-push.md).
Optional: [Desktop notifications with the browser closed](docs/desktop.md) via a small companion app.

---

## What it does

| Situation | Behaviour |
|---|---|
| New notification arrives while you are logged in | One short sound, one bell attention burst, badge count updates |
| Notification stays unread | Bell swings from its crown, and a red disc pulses outward from it on a loop. All configurable. **No repeated sound.** |
| You log in with unread notifications from while you were away | Longer attention burst (default 8s), badge visible immediately on first paint. Sound off by default. |
| You read / clear all notifications | Animation stops, badge disappears, bell returns to normal |
| Several tabs open | Count stays in sync in all of them; only **one** tab plays the sound |
| Several notifications arrive together | Sound is throttled to one per N seconds (default 3s) |

---

## Installation

```bash
cd /path/to/frappe-bench

# 1. Fetch the app (skip if the folder is already in apps/)
bench get-app /path/to/frappe_notification_alerts
#   or: bench get-app https://github.com/parthf/frappe_notification_alerts.git

# 2. Install on a site
bench --site <site-name> install-app frappe_notification_alerts

# 3. Reload the browser (hard refresh so the new JS/CSS are picked up)
```

After installing, **restart the bench** so the background workers pick up the new
`doc_events`, then reload the browser:

```bash
bench restart          # or stop and restart `bench start` in development
```

### If the app folder was copied into `apps/` by hand

`bench get-app` does the registration for you. If the folder was copied in manually,
do it yourself — and clear the cache *before* installing:

```bash
cd /path/to/frappe-bench
./env/bin/pip install -e apps/frappe_notification_alerts
grep -qxF frappe_notification_alerts sites/apps.txt || echo frappe_notification_alerts >> sites/apps.txt
ln -sfn "$PWD/apps/frappe_notification_alerts/frappe_notification_alerts/public" sites/assets/frappe_notification_alerts

bench --site <site-name> clear-cache      # <-- important, see below
bench --site <site-name> install-app frappe_notification_alerts
bench restart
```

> **Why `clear-cache` matters.** Frappe caches the bench-wide app→module map in Redis
> under the `app_modules` key. If that cache was populated before the app folder
> existed, `install-app` scans an empty module list and silently installs the app
> **without creating the `Notification Alert Settings` DocType** — no error is raised.
> The app still works (it falls back to built-in defaults), but the settings form is
> missing. If you hit this, the fix is:
>
> ```bash
> bench --site <site-name> clear-cache
> bench --site <site-name> migrate
> ```

**No `bench build` is required.** The JS/CSS are plain, unbundled assets served
from the `sites/assets/frappe_notification_alerts` symlink. (`bench build` is
harmless if you run it anyway.)

> **Cache-busting.** Frappe serves `/assets` through werkzeug's
> `SharedDataMiddleware`, which sends `Cache-Control: max-age=43200` — browsers
> hold these files for **12 hours** without revalidating. Frappe's own scripts
> dodge this because esbuild gives them content-hashed filenames; a plain path
> has no such escape.
>
> So `hooks.py` appends `?v={__version__}` to both asset paths. **Whenever you
> change the JS or CSS, bump `__version__` in
> `frappe_notification_alerts/__init__.py`** and run
> `bench --site <site> clear-cache`. That changes the URL, so every user picks up
> the new file on their next normal reload.
>
> If you edit the assets *without* bumping the version, no amount of
> `bench build`, `bench migrate` or `bench clear-cache` will help — those are all
> server-side, and the stale copy lives in the browser. Hard refresh
> (`Ctrl`/`Cmd` + `Shift` + `R`) is the manual escape hatch.

Working defaults are applied automatically — the app is fully functional the
moment the page reloads, with no configuration.

### Uninstall

```bash
bench --site <site-name> uninstall-app frappe_notification_alerts
```

Everything this app adds is namespaced (`.nfa-*` CSS classes, `notification_alerts:*`
realtime events, one Single doctype), so removing it leaves no trace.

---

## Project layout

```
frappe_notification_alerts/
├── README.md
├── license.txt
├── pyproject.toml
└── frappe_notification_alerts/
    ├── hooks.py            # every integration point, in one file
    ├── api.py              # settings resolution, unread count, whitelisted endpoints
    ├── boot.py             # extend_bootinfo: settings + count in frappe.boot
    ├── events.py           # doc_events on Frappe's Notification Log
    ├── install.py          # after_install / after_migrate defaults
    ├── modules.txt         # "Notification Alerts"
    ├── public/
    │   ├── js/notification_alerts.js    # listener, bell animation, sound, cross-tab
    │   ├── css/notification_alerts.css  # badge + keyframe animations
    │   └── sounds/notification.wav      # bundled chime (27 KB)
    └── notification_alerts/doctype/notification_alert_settings/
```

---

## Configuration

**Notification Alert Settings** (a Single doctype, System Manager only) holds everything this app does, in three tabs. Open it at:

```
/app/notification-alert-settings
```

| Tab | What it controls |
|---|---|
| **Bell & Sound** | The in-Desk bell animation, badge and sound (the table below) |
| **Browser Push** | Opt-in browser/phone pop-ups: keys, rules, privacy. See [docs/web-push.md](docs/web-push.md) |
| **Desktop App** | The desktop companion: rules, privacy, installer links. See [docs/desktop.md](docs/desktop.md) |

The buttons at the top are grouped by tab (Bell & Sound, Browser Push, Desktop App). Staff manage their own devices on **Browser Notifications** (`/app/notification-push`) and **Desktop Notifications** (`/app/desktop-notifications`).

Bell & Sound settings:

| Setting | Default | Notes |
|---|---|---|
| Enable Enhanced Notification Alerts | ✅ | Master switch; off = stock Frappe behaviour |
| **Bell Animation** | | |
| Enable Bell Animation | ✅ | |
| Bell Icon Style | `Solid` | `Solid` fills the whole bell with colour (uses Frappe's own `es-solid-notification`); `Outline` keeps the stock line icon |
| Bell Icon Size | `20` px | Frappe's stock bell is 16. Clamped to 12–32. The navbar never reflows when the unread state changes |
| Bell Animation Type | `Swing` | `Swing` pivots at the bell's crown so the body arcs left and right, the way a real bell moves. Also `Slide`, `Shake`, `Bounce`, `Pulse`, `Glow`, `Shake and Glow`. Only the **bell** moves — the badge and disc stay put |
| Shake Continuously While Unread | ✅ | Animate non-stop while anything is unread. Turn off for the gentler periodic behaviour |
| Animation Duration | `2` s | Length of one attention burst (periodic mode only) |
| Animation Interval | `20` s | Gap between periodic bursts. Ignored in continuous mode. `0` = animate only on arrival |
| Animate Only When Tab Is Visible | ✅ | Skips bursts in background tabs |
| Highlight Bell Background | ✅ | Coloured disc behind the bell while unread. The bell icon itself always turns red |
| Highlight Style | `Pulsing` | `Pulsing` grows the disc from radius 0 out past the bell and fades it, on a 1.8s loop. `Static` keeps it a constant size |
| Always Colour The Bell | ✅ | Keep the bell red even with nothing unread. Off = red only while unread |
| **Sound** | | |
| Enable Notification Sound | ✅ | Only on arrival — never repeated while merely unread |
| Sound Volume | `0.5` | 0–1 |
| Minimum Seconds Between Sounds | `3` s | Absorbs bursts of notifications |
| Custom Sound URL | *(blank)* | Blank = bundled chime. Any playable URL, e.g. `/assets/frappe/sounds/chime.mp3` |
| Respect User's Mute Sounds Setting | ✅ | Honours the per-user `mute_sounds` flag on User |
| Play Sound In Only One Tab | ✅ | Cross-tab de-duplication |
| **Login / Offline** | | |
| Enable Login Attention Alert | ✅ | |
| Login Attention Duration | `8` s | |
| Play One Attention Sound On Login | ❌ | Off by default; see *Browser autoplay* below |
| **Indicator** | | |
| Show Unread Count Badge | ✅ | Red badge on the bell's top-right corner |
| Maximum Count To Display | `99` | Higher counts render as `99+` |
| Show Unread Count In Browser Tab Title | ✅ | Prefixes the tab title with `(n)` |
| **Advanced** | | |
| Background Refresh Interval | `180` s | Safety-net poll, visible tabs only. `0` disables |
| Enable Debug Logging In Browser Console | ❌ | Logs every decision the app makes |

Saving the form pushes the new settings to **every open Desk session immediately** —
no reload needed. The form also has a **Preview Alert** button that fires one burst
plus one sound using the values currently on screen, without saving.

---

## How it works — the integration points

Everything below is a documented, supported Frappe extension point.

### Server

| Hook | Used for |
|---|---|
| `app_include_js` / `app_include_css` | Injects the client script and stylesheet into the Desk. Plain asset paths, so no esbuild bundle and no `bench build`. |
| `extend_bootinfo` → `boot.boot_session` | Ships settings **and the current unread count** inside `frappe.boot.notification_alerts`. This is what makes the "logged in with notifications waiting" case instant — the bell can start alerting on the first paint, with zero extra round trips. |
| `doc_events` on `Notification Log` (`after_insert`, `on_update`, `on_trash`) | The single generic integration point. *Every* notification in the standard bell is a `Notification Log` row, whichever app created it, so hooking this one doctype covers all of them. Each hook publishes a realtime event carrying an authoritative unread count. |
| `after_install` / `after_migrate` | Materialises the settings Single with defaults, and back-fills fields added by later versions of this app. |

Whitelisted endpoints (`frappe_notification_alerts.api`):

- `get_state()` — settings + unread count. Only used if the boot payload is missing (app installed mid-session).
- `get_unread_count_for_current_user()` — cheap recount, used by the poll.
- `sync_unread_count()` — recount **and** publish to every session of the current user. Called after mark-as-read interactions.

Realtime events published (all into the user's own socket.io room, except settings):

| Event | When |
|---|---|
| `notification_alerts:new` | A `Notification Log` row was inserted. Payload: `unread_count`, `name`, `type`, `subject` |
| `notification_alerts:refresh` | Count may have changed (row updated/deleted, or a mark-as-read sync) |
| `notification_alerts:settings_updated` | An admin saved the settings doc (site-wide broadcast) |

### Client

| Frappe API / event | Used for |
|---|---|
| `frappe.boot.notification_alerts` | Initial settings + count, available before the navbar renders |
| `frappe.realtime.on("notification_alerts:*")` | This app's own events |
| `frappe.realtime.on("notification")` | Frappe's **core** event, used as a fallback: if this app's event has not arrived within 1.5s, the client recounts and alerts anyway. Keeps the app working even if the doc hooks cannot run. |
| `frappe.realtime.on("indicator_hide")` | Frappe's core "the dropdown was opened somewhere" event → triggers a recount |
| `$(document).on("toolbar_setup")` | Re-attaches to the bell if the navbar is re-rendered by a theme or another app |
| `$(document).on("page-change")` | Re-applies the `(n)` browser-tab title, which the router rewrites on every route change |
| `frappe.boot.desk_settings.notifications` | If the site has the bell disabled, this app stays completely inert |
| `frappe.boot.user.mute_sounds` | Honoured when *Respect User's Mute Sounds Setting* is on |
| DOM: `.navbar .dropdown-notifications .notifications-icon` | The bell button. Read only — the app appends its own badge element and toggles its own `.nfa-*` classes; it never modifies Frappe's markup or its `.notifications-seen` / `.notifications-unseen` logic |

### Detecting "marked as read"

Frappe marks notifications read via `frappe.db.set_value`, which deliberately
**skips document hooks** — so there is no server-side event to hook. The client
therefore watches for the interactions in the DOM (clicks on `.mark-all-read`,
`.mark-as-read`, a notification item, and the dropdown opening/closing) and calls
`sync_unread_count()`, which recounts *and* broadcasts to the user's other sessions.
Changes made through the Notification Log list/form view go through normal
document hooks and are caught server-side by `on_update`.

Layered on top, so no single mechanism is a point of failure:

1. Realtime events (instant, all devices)
2. Cross-tab `BroadcastChannel` (instant, same browser)
3. Window focus recount (throttled to once per 10s)
4. `visibilitychange` recount
5. A visible-tabs-only poll (default 180s, configurable, can be turned off)

---

## Browser behaviour

**Autoplay.** Chrome, Edge and Firefox all block audio until the page has been
interacted with. The app handles this rather than failing silently:

- It listens for `pointerdown` / `keydown` / `touchstart` to unlock audio.
- If a `play()` call is rejected by the autoplay policy, the sound is **queued** and
  played on the user's next interaction instead of being dropped. The unlock listener
  is re-armed each time, so a sound blocked long after page load is still heard.
- *Play One Attention Sound On Login* is **off by default**, because a sound at page
  load — before any interaction — is the case browsers block most reliably.

**Multiple tabs.** Only one tab plays each sound. Two mechanisms combine: a
`localStorage` claim keyed on the notification's name (with a small random delay so
two tabs woken by the same socket event do not claim in the same millisecond), plus a
`BroadcastChannel` message telling the other tabs the sound is handled. The unread
count is broadcast between tabs too, so reading a notification in one tab clears the
badge in the others immediately.

This app uses **its own** `BroadcastChannel("frappe_notification_alerts")`, not
Frappe's internal `frappe.broadcast` (which its own source marks as *not public API*).

**Background tabs.** Periodic animation is skipped while the tab is hidden (on by
default) and polling is suspended entirely. Both resume on `visibilitychange`.

**Reduced motion.** Users whose OS requests reduced motion get a gentle opacity fade
instead of any movement, so the bell still draws attention without motion that could
trigger sensitivity.

**Compatibility.** The bundled sound is a 27 KB mono WAV, which every current browser
plays natively. The client is plain ES2017 — no build step, no transpiling.

---

## Testing

### 1. Real-time notification (sound + animation)

```bash
bench --site <site-name> console
```

```python
frappe.get_doc({
    "doctype": "Notification Log",
    "for_user": "your.user@example.com",   # a user who is logged in right now
    "subject": "Test notification from the console",
    "type": "Alert",
}).insert(ignore_permissions=True)
frappe.db.commit()
```

Expected, in that user's open Desk tab: one chime, the bell shakes for ~2s, the
badge appears showing `1`, and the browser tab title becomes `(1) …`.

> Click anywhere in the page once before running this — that satisfies the browser's
> autoplay requirement. If you do not, the animation still fires and the sound plays
> on your next click.

### 2. Continued attention while unread

Leave the notification unread and watch the bell: it sits in a red disc, is red
itself, and shakes without stopping — and never makes another sound. Turn
*Shake Continuously While Unread* off and it should instead run a short burst
every 20 seconds.

### 3. Animation stops when cleared

Open the bell dropdown and click **Mark all as read**. The badge, the tab-title
prefix and the animation should all stop within about a second.

### 4. Offline / login attention

1. Log out (or use a second browser).
2. From `bench console`, insert a `Notification Log` for that user as above.
3. Log back in.

Expected: the badge is visible as soon as the Desk paints, and the bell runs a
longer (~8s) attention burst. No sound, unless *Play One Attention Sound On Login*
is enabled — in which case it plays on your first click.

### 5. Multiple tabs

Open the Desk in two tabs, insert a notification. Both bells animate and both badges
update; **only one** tab makes a sound. Mark it read in one tab — the other tab's
badge clears immediately.

### 6. Burst of notifications

Insert five `Notification Log` rows in a loop. Expect the badge to reach `5` and at
most one sound (the 3s throttle absorbs the rest).

### 7. Coverage across notification sources

Confirm it fires for notifications this app knows nothing about:

- **Assignment** — assign any document to the user (ToDo / assignment sidebar).
- **Mention** — `@mention` the user in a comment.
- **Share** — share a document with the user.
- **Another app** — anything that calls
  `frappe.desk.doctype.notification_log.notification_log.enqueue_create_notification`.

All are `Notification Log` rows, so all behave identically.

### 8. Settings

Open **Notification Alert Settings**, change *Bell Animation Type* to `Glow`, and hit
**Preview Alert** to see it without saving. Save, and confirm an already-open second
tab picks up the new animation with no reload.

Turn *Enable Enhanced Notification Alerts* off and confirm the badge and animation
disappear and the stock Frappe bell behaviour is untouched.

### 9. Diagnostics

Enable *Enable Debug Logging In Browser Console*, reload, and watch the console for
`[notification-alerts]` lines explaining every count update and every sound decision
(including why a sound was skipped).

---

## Frappe upgrade compatibility

The app is built to survive Frappe upgrades:

- **No core file is modified**, so nothing is lost on `bench update`.
- **No Frappe class is monkey-patched** and **no whitelisted method is overridden**,
  so it cannot conflict with Frappe changing its own internals — or with another app
  that overrides the same method.
- **Frappe's markup is never edited**, only added to. The app appends its own
  glyph and badge to the bell button and toggles its own `.nfa-*` classes. In
  `Solid` mode it hides Frappe's two icon spans with scoped CSS rather than
  replacing them, so removing the class restores the stock bell exactly.
- The highlight disc is drawn with padding plus an equal negative margin, so the
  rest of the navbar never shifts when the unread state appears or clears.
- **Frappe's own bell logic is untouched.** The app never toggles
  `.notifications-seen` / `.notifications-unseen`; it layers its own badge and
  classes alongside them.

Its surface area on Frappe is deliberately small — four things:

| Dependency | Risk | Mitigation |
|---|---|---|
| `Notification Log` doctype with `for_user` / `read` fields | Very low — it is the backbone of Frappe's notification system | Count queries are wrapped; a failure returns `0` rather than breaking the Desk |
| Realtime events `notification` / `indicator_hide` | Low | The app publishes its own events too; either path alone is sufficient |
| Selector `.navbar .dropdown-notifications .notifications-icon` | Low, but the most likely thing to change in a redesign | The app retries for 15s, logs and gives up quietly. It re-attaches on `toolbar_setup`. If the selector ever changes, this is the **one line** to update |
| Espresso icon variables (`--icon-stroke`) for recolouring the bell | Low | Purely cosmetic — if the variable is renamed the bell stops turning red, but the badge, disc and animation are unaffected |
| The `es-solid-notification` symbol, for the solid bell | Low | Checked at runtime. If it is missing the app logs it and silently keeps Frappe's outline bell, rather than rendering an empty icon |
| `frappe.boot`, `frappe.realtime`, `frappe.xcall` | Very low — long-standing public APIs | Boot payload absence falls back to an explicit `get_state()` call |

Every server entry point is wrapped so that a failure degrades the feature rather
than the Desk: a broken boot hook logs an error and the client falls back to fetching
state; a Redis outage means realtime events are dropped but focus/poll refresh keeps
the count correct.

Tested against **Frappe v15**. Nothing it uses is v15-specific.

---

## License

MIT
