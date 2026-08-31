# Copyright (c) 2026, Parth Fadadu
# License: MIT. See license.txt

"""Server side of the enhanced notification alerts.

Everything here is deliberately generic: it reads Frappe's own `Notification Log`
doctype and nothing else, so it works for system notifications, assignments,
mentions, shares, energy points, workflow notifications and any notification
raised by any other installed app.
"""

import frappe
from frappe.utils import cint, flt

SETTINGS_DOCTYPE = "Notification Alert Settings"

#: Fallback used when the Single doc has never been saved, or when an app
#: upgrade introduces a field that the stored doc does not have yet.
DEFAULT_SETTINGS = {
	"enabled": 1,
	"enable_bell_animation": 1,
	"animation_type": "Swing",
	"animation_duration": 2.0,
	"animation_interval": 20,
	"continuous_animation": 1,
	"animate_only_when_visible": 1,
	"highlight_bell_background": 1,
	"highlight_style": "Pulsing",
	"bell_icon_style": "Solid",
	"bell_icon_size": 20,
	"always_colour_bell": 1,
	"enable_sound": 1,
	"sound_volume": 0.5,
	"sound_throttle_seconds": 3,
	"custom_sound_url": "",
	"respect_user_mute": 1,
	"cross_tab_sound_dedupe": 1,
	"enable_login_attention": 1,
	"login_attention_duration": 8,
	"play_sound_on_login": 0,
	"show_unread_count": 1,
	"max_count_display": 99,
	"update_page_title": 1,
	"refresh_interval": 180,
	"debug_logging": 0,
}

INT_FIELDS = (
	"enabled",
	"enable_bell_animation",
	"continuous_animation",
	"animate_only_when_visible",
	"highlight_bell_background",
	"always_colour_bell",
	"bell_icon_size",
	"enable_sound",
	"sound_throttle_seconds",
	"respect_user_mute",
	"cross_tab_sound_dedupe",
	"enable_login_attention",
	"login_attention_duration",
	"play_sound_on_login",
	"show_unread_count",
	"max_count_display",
	"update_page_title",
	"refresh_interval",
	"debug_logging",
)

FLOAT_FIELDS = ("animation_duration", "sound_volume")

DEFAULT_SOUND_URL = "/assets/frappe_notification_alerts/sounds/notification.wav"

#: Realtime event fired when a brand new Notification Log row is created.
EVENT_NEW = "notification_alerts:new"
#: Realtime event fired whenever the unread count may have changed.
EVENT_REFRESH = "notification_alerts:refresh"
#: Realtime event fired when an administrator saves the settings doc.
EVENT_SETTINGS = "notification_alerts:settings_updated"


def get_settings() -> dict:
	"""Return effective settings as a plain dict, with defaults filled in.

	Uses ``get_cached_doc`` so this costs nothing after the first call; Frappe
	invalidates that cache automatically when the Single doc is saved.
	"""
	values = dict(DEFAULT_SETTINGS)

	try:
		doc = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	except Exception:
		# Doctype not migrated yet (e.g. during install) - fall back to defaults.
		return _normalise(values)

	for key in DEFAULT_SETTINGS:
		value = doc.get(key)
		if value is None or value == "":
			continue
		values[key] = value

	return _normalise(values)


def _normalise(values: dict) -> dict:
	for key in INT_FIELDS:
		values[key] = cint(values.get(key))

	for key in FLOAT_FIELDS:
		values[key] = flt(values.get(key))

	values["animation_duration"] = max(0.5, min(30.0, values["animation_duration"] or 2.0))
	values["sound_volume"] = max(0.0, min(1.0, values["sound_volume"]))
	values["max_count_display"] = max(1, values["max_count_display"] or 99)

	# A poll faster than 15s is never useful; realtime already covers that.
	if values["refresh_interval"] and values["refresh_interval"] < 15:
		values["refresh_interval"] = 15

	values["sound_url"] = (values.get("custom_sound_url") or "").strip() or DEFAULT_SOUND_URL
	values.pop("custom_sound_url", None)

	return values


def get_unread_count(user: str | None = None) -> int:
	"""Number of unread `Notification Log` rows for a user."""
	user = user or frappe.session.user

	if not user or user == "Guest":
		return 0

	try:
		return frappe.db.count("Notification Log", {"for_user": user, "read": 0})
	except Exception:
		# Table missing during a partial migration - never break the Desk over this.
		return 0


@frappe.whitelist()
def get_state() -> dict:
	"""Full client state: settings plus the current unread count."""
	settings = get_settings()
	return {
		"settings": settings,
		"unread_count": get_unread_count() if settings["enabled"] else 0,
	}


@frappe.whitelist()
def get_unread_count_for_current_user() -> int:
	"""Lightweight endpoint used by the periodic/focus refresh."""
	return get_unread_count()


@frappe.whitelist()
def sync_unread_count() -> int:
	"""Recount and push the result to *every* session of the current user.

	The Desk marks notifications as read through ``frappe.db.set_value``, which
	deliberately skips document hooks. The client calls this after any
	mark-as-read interaction so the user's other tabs, browsers and devices
	stay in sync.
	"""
	count = get_unread_count()
	publish(EVENT_REFRESH, frappe.session.user, count)
	return count


def publish(event: str, user: str, count: int, extra: dict | None = None, after_commit: bool = False):
	"""Emit a realtime event into a single user's room."""
	if not user or user == "Guest":
		return

	message = {"unread_count": cint(count)}
	if extra:
		message.update(extra)

	try:
		frappe.publish_realtime(event, message, user=user, after_commit=after_commit)
	except Exception:
		# Redis/socketio unavailable - the client's focus + poll refresh still works.
		frappe.logger("frappe_notification_alerts").debug(f"could not publish {event}", exc_info=True)
