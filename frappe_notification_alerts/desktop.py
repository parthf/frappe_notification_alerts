"""Desktop companion channel: rules, a durable per-user feed, pairing and device tokens.

The companion app never holds a Frappe session. It holds one random device token,
sent in ``X-NFA-Device-Token``, that can only read that user's desktop alert feed
and disconnect its own device. Not ``Authorization: Bearer``: Frappe would treat
that as an OAuth token and reject the request before our code runs.

Delivery status is deliberately narrow:
- a ``Desktop Alert`` row exists     -> queued: ERPNext saved it for the user's devices
- ``received_on`` is set             -> received: a companion fetched it and polled again
Neither means the person saw it.
"""

import hashlib
import json
import secrets
from datetime import timedelta

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_datetime, get_url, now_datetime

from frappe_notification_alerts import web_push
from frappe_notification_alerts.channel_settings import SETTINGS, channel

DEVICE = "Desktop Device"
ALERT = "Desktop Alert"
TOKEN_HEADER = "X-NFA-Device-Token"
SCHEME = "erpnext-alerts"
DEVICE_LIMIT = 8
PAIR_TTL = 300
POLL_SECONDS = 15
FEED_LIMIT = 50
#: Alerts older than this on fetch (e.g. after a week switched off) go to the inbox without a pop-up.
POPUP_MAX_AGE = timedelta(hours=6)
#: last_check_in is rewritten at most this often, so a 15s poll is not a 15s DB write.
SEEN_EVERY = timedelta(seconds=60)
ONLINE_WINDOW = timedelta(minutes=2)
#: Per-user choice when both Browser Push and Desktop could pop up.
PREF_KEY = "nfa_popup_channel"
POPUP_CHANNELS = ("Desktop", "Browser", "Both")
TEST_EVENT = "notification_alerts.test"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------


def settings():
	return channel("desktop")


def active(config=None):
	config = config or settings()
	return bool(cint(config.enabled))


def has_device(user):
	return bool(user) and user != "Guest" and bool(frappe.db.exists(DEVICE, {"user": user}))


def popup_channel(user):
	value = frappe.defaults.get_user_default(PREF_KEY, user=user)
	return value if value in POPUP_CHANNELS else "Desktop"


def eligible(user, doctype, event):
	"""Cheap checks first: site switch, rule, and at least one connected computer."""
	config = settings()
	return active(config) and web_push.rule_for(config, doctype, event)[0] and has_device(user)


def record(*, user, doctype, name, event, title, message, notification_id, popup=True, test=False):
	"""Insert one feed row inside the caller's transaction, so a rollback removes it too."""
	if not test and not eligible(user, doctype, event):
		return False
	if not web_push.can_receive(user, doctype, name):
		return False
	frappe.get_doc({
		"doctype": ALERT, "user": user, "event_key": event,
		"title": (title or "")[:160], "message": (message or "")[:2000],
		"document_type": doctype, "document_name": name,
		"notification_id": str(notification_id or "")[:140], "popup": 1 if popup else 0,
	}).insert(ignore_permissions=True)
	return True


def latest_id(user):
	from frappe.query_builder.functions import Max

	alert = frappe.qb.DocType(ALERT)
	return cint(frappe.qb.from_(alert).select(Max(alert.name)).where(alert.user == user).run()[0][0])


def cleanup():
	"""Daily: keep the feed bounded. The bell's Notification Log is untouched."""
	days = max(1, cint(settings().retention_days) or 30)
	frappe.db.delete(ALERT, {"creation": ("<", add_to_date(now_datetime(), days=-days))})


# ---------------------------------------------------------------------------
# Device-token endpoints (no session; the token is the only credential)
# ---------------------------------------------------------------------------


def _hash(token):
	return hashlib.sha256(token.encode()).hexdigest()


def _device():
	token = frappe.get_request_header(TOKEN_HEADER) or ""
	if not (30 <= len(token) <= 128) or not token.isascii():
		raise frappe.AuthenticationError(_("Desktop device is not connected."))
	row = frappe.db.get_value(
		DEVICE, {"token_hash": _hash(token)},
		["name", "user", "last_alert_id", "last_check_in", "app_version"], as_dict=True,
	)
	if not row or not frappe.db.get_value("User", row.user, "enabled"):
		raise frappe.AuthenticationError(_("Desktop device is not connected."))
	return row


def _payload(config, row, rules, now):
	title, body = row.title or "", row.message or ""
	if row.event_key == TEST_EVENT:
		pass  # fixed wording, no business data: always shown so people recognise the test
	elif cint(config.show_details):
		title = next((r.title_override for r in rules if r.title_override), None) or title
		body = next((r.message_override for r in rules if r.message_override), None) or body
	else:
		title, body = "", ""
	created = get_datetime(row.creation)
	return {
		"id": cint(row.name),
		"created": created.isoformat(),
		"event": row.event_key,
		"popup": bool(cint(row.popup)) and now - created <= POPUP_MAX_AGE,
		# What the OS pop-up (and so the lock screen) shows. Generic unless enabled.
		"notification": {
			"title": str(title or config.default_title or "ERPNext")[:100],
			"body": str(body or config.default_message or "You have a new notification.")[:300],
		},
		# What the companion's own inbox window shows, once the access check passed.
		"inbox": {
			"title": (row.title or config.default_title or "ERPNext")[:160],
			"body": (row.message or "")[:300],
			"doctype": row.document_type or "",
			"name": row.document_name or "",
		},
		"url": web_push.record_url(row.document_type, row.document_name),
	}


def _visible(config, rows, user, now, recheck_rules=True):
	"""Drop rows whose rule was switched off or whose record the user can no longer read."""
	out = []
	for row in rows:
		allowed, rules = web_push.rule_for(config, row.document_type, row.event_key)
		if row.event_key == TEST_EVENT:
			allowed, rules = True, ()
		if (recheck_rules and not allowed) or not web_push.can_receive(user, row.document_type, row.document_name):
			continue
		out.append(_payload(config, row, rules, now))
	return out


FIELDS = ["name", "creation", "event_key", "title", "message", "document_type", "document_name", "popup"]


@frappe.whitelist(allow_guest=True, methods=["POST"])
def poll(after=0, app_version=None):
	"""New alerts after ``after``. Calling with ``after=N`` also confirms receipt of 1..N."""
	device = _device()
	after = max(0, cint(after))
	now = now_datetime()
	updates = {}
	if not device.last_check_in or now - get_datetime(device.last_check_in) >= SEEN_EVERY:
		updates["last_check_in"] = now
	if app_version and str(app_version)[:40] != device.app_version:
		updates["app_version"] = str(app_version)[:40]
	if after > cint(device.last_alert_id):
		updates["last_alert_id"] = after
		alert = frappe.qb.DocType(ALERT)
		(
			frappe.qb.update(alert).set(alert.received_on, now).set(alert.received_by, device.name)
			# Only the range this device fetched since its last receipt (or since pairing).
			.where(
				(alert.user == device.user) & (alert.name > cint(device.last_alert_id))
				& (alert.name <= after) & alert.received_on.isnull()
			)
		).run()
	if updates:
		frappe.db.set_value(DEVICE, device.name, updates, update_modified=False)

	config = settings()
	rows = frappe.get_all(
		ALERT, filters={"user": device.user, "name": (">", after)}, fields=FIELDS,
		order_by="name asc", limit_page_length=FEED_LIMIT,
	)
	cursor = max([after, *(cint(row.name) for row in rows)])
	enabled = active(config)
	return {
		"enabled": enabled,
		"alerts": _visible(config, rows, device.user, now) if enabled else [],
		"cursor": cursor,
		"more": len(rows) == FEED_LIMIT,
		"poll_seconds": max(POLL_SECONDS, cint(config.poll_seconds) or POLL_SECONDS),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def recent(limit=20):
	"""The latest alerts for the companion inbox (e.g. after a reinstall). Never pops up."""
	device = _device()
	config = settings()
	rows = frappe.get_all(
		ALERT, filters={"user": device.user}, fields=FIELDS,
		order_by="name desc", limit_page_length=max(1, min(50, cint(limit))),
	)
	alerts = _visible(config, rows, device.user, now_datetime(), recheck_rules=False)
	for alert in alerts:
		alert["popup"] = False
	return {"alerts": alerts}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def disconnect():
	"""The companion's own 'Disconnect' button."""
	device = _device()
	frappe.db.delete(DEVICE, {"name": device.name, "user": device.user})
	return {"connected": False}


# ---------------------------------------------------------------------------
# Pairing: Desk session approves, companion claims with a one-use code
# ---------------------------------------------------------------------------


def _session_user():
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Sign in to manage desktop notifications."), frappe.PermissionError)
	return user


def _pair_key(code):
	return frappe.cache.make_key(f"nfa:desktop_pair:{_hash(code)}")


def _done_key(code):
	return frappe.cache.make_key(f"nfa:desktop_pair_done:{_hash(code)}")


def _session_alive(sid, user):
	# tabSessions has no `name` or `modified` column, so frappe.db.exists() cannot be used.
	sessions = frappe.qb.DocType("Sessions")
	return bool(
		frappe.qb.from_(sessions).select(sessions.sid)
		.where((sessions.sid == sid) & (sessions.user == user)).limit(1).run()
	)


def normalise_code(code):
	return "".join(ch for ch in str(code or "").upper() if ch in CODE_ALPHABET)[:16]


@frappe.whitelist(methods=["POST"])
def start_pairing():
	user = _session_user()
	if not active():
		frappe.throw(_("Desktop notifications are not enabled for this site."))
	if frappe.db.count(DEVICE, {"user": user}) >= DEVICE_LIMIT:
		frappe.throw(_("Device limit reached. Disconnect a computer before adding another."))
	if not frappe.cache.set(frappe.cache.make_key(f"nfa:desktop_pair_rate:{user}"), "1", nx=True, ex=5):
		frappe.throw(_("Please wait a few seconds and try again."))
	code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
	frappe.cache.set(_pair_key(code), json.dumps({"user": user, "sid": frappe.session.sid}), ex=PAIR_TTL)
	site = get_url()
	from urllib.parse import urlencode

	return {
		"code": f"{code[:4]}-{code[4:]}",
		"site": site,
		"expires_in": PAIR_TTL,
		"link": f"{SCHEME}://pair?{urlencode({'site': site, 'code': code})}",
	}


@frappe.whitelist(methods=["GET"])
def pairing_status(code):
	_session_user()
	device = frappe.cache.get(_done_key(normalise_code(code)))
	if not device:
		return {"connected": False}
	device = frappe.safe_decode(device)
	row = frappe.db.get_value(DEVICE, {"name": device, "user": frappe.session.user}, "device_name")
	return {"connected": bool(row), "device_name": row}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=600)
def claim(code, device_name=None, platform=None, app_version=None):
	"""Exchange a one-use pairing code for this device's own token. Returned exactly once."""
	code = normalise_code(code)
	raw = frappe.cache.getdel(_pair_key(code)) if len(code) == 8 else None
	if not raw:
		frappe.throw(_("This code has expired or was already used. Click Connect this computer again."),
					 frappe.AuthenticationError)
	data = json.loads(frappe.safe_decode(raw))
	user = data["user"]
	# Tied to the approving Desk session: logging out before the app claims cancels it.
	if not _session_alive(data["sid"], user) or not frappe.db.get_value("User", user, "enabled"):
		frappe.throw(_("The ERPNext session that approved this computer has ended. Try again."),
					 frappe.AuthenticationError)
	if frappe.db.count(DEVICE, {"user": user}) >= DEVICE_LIMIT:
		frappe.throw(_("Device limit reached. Disconnect a computer before adding another."))
	token = secrets.token_urlsafe(32)
	cursor = latest_id(user)
	device = frappe.get_doc({
		"doctype": DEVICE, "user": user, "token_hash": _hash(token),
		"device_name": (str(device_name or "").strip() or "Computer")[:80],
		"platform": str(platform or "")[:40], "app_version": str(app_version or "")[:40],
		"last_alert_id": cursor, "last_check_in": now_datetime(),
	}).insert(ignore_permissions=True)
	frappe.cache.set(_done_key(code), device.name, ex=PAIR_TTL)
	return {
		"token": token, "device": device.name, "user": user,
		"full_name": frappe.utils.get_fullname(user), "site": get_url(),
		"cursor": cursor, "poll_seconds": max(POLL_SECONDS, cint(settings().poll_seconds) or POLL_SECONDS),
	}


# ---------------------------------------------------------------------------
# Desk page RPCs (session user manages only their own computers)
# ---------------------------------------------------------------------------


def _devices(user):
	now = now_datetime()
	rows = frappe.get_all(
		DEVICE, filters={"user": user},
		fields=["name", "device_name", "platform", "app_version", "creation", "last_check_in"],
		order_by="creation desc",
	)
	for row in rows:
		row.online = bool(row.last_check_in) and now - get_datetime(row.last_check_in) <= ONLINE_WINDOW
	return rows


@frappe.whitelist(methods=["GET"])
def page_state():
	user = _session_user()
	config = settings()
	return {
		"enabled": active(config),
		"downloads": {
			"linux": config.linux_download_url or "",
			"windows": config.windows_download_url or "",
			"macos": config.macos_download_url or "",
		},
		"devices": _devices(user),
		"device_limit": DEVICE_LIMIT,
		"popup_channel": popup_channel(user),
		"has_browser_push": bool(frappe.db.exists(web_push.SUBSCRIPTION, {"user": user})),
		"is_manager": "System Manager" in frappe.get_roles(user),
	}


@frappe.whitelist(methods=["POST"])
def revoke(device):
	user = _session_user()
	frappe.db.delete(DEVICE, {"name": device, "user": user})
	return {"devices": _devices(user)}


@frappe.whitelist(methods=["POST"])
def set_popup_channel(channel):
	user = _session_user()
	if channel not in POPUP_CHANNELS:
		frappe.throw(_("Choose Desktop, Browser or Both."))
	frappe.defaults.set_user_default(PREF_KEY, channel, user=user)
	return {"popup_channel": channel}


@frappe.whitelist(methods=["POST"])
def send_test():
	"""A generic test to the current user's own connected computers, at most once a minute."""
	user = _session_user()
	if not active():
		frappe.throw(_("Desktop notifications are not enabled for this site."))
	if not has_device(user):
		frappe.throw(_("Connect this computer first."))
	if not frappe.cache.set(frappe.cache.make_key(f"nfa:desktop_test:{user}"), "1", nx=True, ex=60):
		frappe.throw(_("Wait a minute before sending another test."))
	record(
		user=user, doctype=None, name=None, event=TEST_EVENT,
		title=_("Test notification"), message=_("Desktop notifications are working on this computer."),
		notification_id=secrets.token_hex(8), test=True,
	)
	return {"status": "queued"}


@frappe.whitelist(methods=["GET"])
def diagnose(user, document_type=None, event_key=None):
	"""Explain to an admin why a user did or did not get a desktop alert."""
	frappe.only_for("System Manager")
	config = settings()
	event_key = event_key or "frappe.notification.alert"
	allowed = web_push.rule_for(config, document_type or None, event_key)[0]
	alerts = frappe.get_all(
		ALERT, filters={"user": user},
		fields=["name", "creation", "title", "event_key", "document_type", "document_name", "received_on"],
		order_by="name desc", limit_page_length=10,
	)
	return {
		"site_enabled": active(config),
		"user_enabled": bool(frappe.db.get_value("User", user, "enabled")),
		"rule_allows": bool(allowed),
		"event_key": event_key,
		"devices": _devices(user),
		"popup_channel": popup_channel(user),
		"recent_alerts": alerts,
	}
