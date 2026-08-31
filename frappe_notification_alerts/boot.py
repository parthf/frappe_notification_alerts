# Copyright (c) 2026, Parth Fadadu
# License: MIT. See license.txt

import frappe

from frappe_notification_alerts.api import get_settings, get_unread_count


def boot_session(bootinfo):
	"""Ship settings + the current unread count with the Desk boot payload.

	This is what makes the "you were offline, look at the bell" case instant:
	by the time the navbar renders, the client already knows the count without
	waiting for an extra round trip.

	Registered via the ``extend_bootinfo`` hook.
	"""
	if frappe.session.user == "Guest":
		return

	try:
		settings = get_settings()
		bootinfo.notification_alerts = {
			"settings": settings,
			"unread_count": get_unread_count() if settings["enabled"] else 0,
		}
	except Exception:
		# Boot must never fail because of this app.
		frappe.log_error(title="Notification Alerts: boot_session failed")
