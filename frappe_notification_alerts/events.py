# Copyright (c) 2026, Parth Fadadu
# License: MIT. See license.txt

"""Document hooks on Frappe's stock `Notification Log`.

These are registered through ``doc_events`` in hooks.py, so no Frappe file is
patched. They run *in addition to* Frappe's own `after_insert`, which already
emits the core ``notification`` realtime event.
"""

import frappe

from frappe_notification_alerts.delivery import from_notification_log

from frappe_notification_alerts.api import (
	EVENT_NEW,
	EVENT_REFRESH,
	get_settings,
	get_unread_count,
	publish,
)


def on_notification_log_insert(doc, method=None):
	"""Schedule background delivery and update the existing bell."""
	from_notification_log(doc)
	if not _is_enabled():
		return

	publish(
		EVENT_NEW,
		doc.for_user,
		get_unread_count(doc.for_user),
		extra={
			"name": doc.name,
			"type": doc.type,
			"subject": doc.subject,
			"read": frappe.utils.cint(doc.read),
		},
		after_commit=True,
	)


def on_notification_log_change(doc, method=None):
	"""Read/unread state or the row itself changed: push a fresh count."""
	# `Document.insert()` runs on_update as well as after_insert, and the insert
	# hook above has already published an authoritative count. Skip the duplicate.
	if doc.flags.in_insert:
		return

	if not _is_enabled():
		return

	publish(EVENT_REFRESH, doc.for_user, get_unread_count(doc.for_user), after_commit=True)


def _is_enabled() -> bool:
	try:
		return bool(get_settings()["enabled"])
	except Exception:
		return False
