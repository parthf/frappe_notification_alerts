from frappe_notification_alerts import __version__ as app_version

app_name = "frappe_notification_alerts"
app_title = "Notification Alerts"
app_publisher = "Parth Fadadu"
app_description = (
	"Enhanced, attention-grabbing alerts for the standard Frappe notification bell: "
	"animated bell, unread count badge, notification sound and login attention."
)
app_email = "parth510f@gmail.com"
app_license = "mit"

# ---------------------------------------------------------------------------
# Desk assets
# ---------------------------------------------------------------------------
# Plain (non-bundled) asset paths. They are served straight from
# sites/assets/frappe_notification_alerts/, which bench symlinks to this app's
# `public` folder on install - so no `bench build` / esbuild step is required.
#
# The `?v=` is not decoration. Frappe serves /assets through werkzeug's
# SharedDataMiddleware, which sends `Cache-Control: max-age=43200` (12 hours).
# Frappe's own scripts dodge that because esbuild gives them content-hashed
# filenames; a plain path has no such escape, so without a version marker a
# browser keeps serving a stale copy for half a day and no amount of
# `bench build` / `bench clear-cache` / normal reload can dislodge it.
#
# Bump __version__ in frappe_notification_alerts/__init__.py whenever you change
# the JS or CSS - that is what invalidates every user's cached copy.
app_include_js = [f"/assets/frappe_notification_alerts/js/notification_alerts.js?v={app_version}"]
app_include_css = [f"/assets/frappe_notification_alerts/css/notification_alerts.css?v={app_version}"]

# ---------------------------------------------------------------------------
# Boot
# ---------------------------------------------------------------------------
# Ships settings + the current unread count inside frappe.boot, so the bell can
# start alerting on the very first paint after login.
extend_bootinfo = ["frappe_notification_alerts.boot.boot_session"]

# ---------------------------------------------------------------------------
# Document hooks on Frappe's own Notification Log
# ---------------------------------------------------------------------------
# Every notification that reaches the standard bell - system, assignment,
# mention, share, energy point, workflow, or one raised by any other installed
# app - is a `Notification Log` row, so hooking this one doctype covers all of
# them without knowing anything about their source.
doc_events = {
	"Notification Log": {
		"after_insert": "frappe_notification_alerts.events.on_notification_log_insert",
		"on_update": "frappe_notification_alerts.events.on_notification_log_change",
		"on_trash": "frappe_notification_alerts.events.on_notification_log_change",
	}
}

# ---------------------------------------------------------------------------
# Install / migrate
# ---------------------------------------------------------------------------
after_install = "frappe_notification_alerts.install.after_install"
after_migrate = "frappe_notification_alerts.install.after_migrate"

# ---------------------------------------------------------------------------
# Desktop companion feed retention
# ---------------------------------------------------------------------------
scheduler_events = {
	"daily": ["frappe_notification_alerts.desktop.cleanup"],
}
