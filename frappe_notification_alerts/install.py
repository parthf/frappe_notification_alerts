# Copyright (c) 2026, Parth Fadadu
# License: MIT. See license.txt

import frappe

from frappe_notification_alerts.api import DEFAULT_SETTINGS, SETTINGS_DOCTYPE

#: Browser Push and Desktop App tab defaults. Both channels stay off until an admin enables them.
CHANNEL_DEFAULTS = {
	"push_delivery_mode": "Only enabled rules",
	"push_default_title": "ERPNext",
	"push_default_message": "You have a new notification.",
	"desktop_delivery_mode": "Only enabled rules",
	"desktop_default_title": "ERPNext",
	"desktop_default_message": "You have a new notification.",
	"desktop_poll_seconds": 15,
	"desktop_retention_days": 30,
}


def after_install():
	"""Materialise the settings Single so admins see the defaults populated.

	The app works without this (an unsaved Single already resolves to its field
	defaults, and `api.get_settings` fills any gap), but a saved doc makes the
	configuration form self-explanatory on first open.
	"""
	apply_defaults()


def after_migrate():
	"""Fill in any field added by a newer version of this app."""
	apply_defaults(only_missing=True)


def get_stored_fieldnames() -> set[str]:
	"""Fieldnames that actually have a row in `tabSingles` for our settings doc."""
	# order_by=None is required: get_values defaults to ordering by `modified`,
	# and tabSingles has no such column.
	return set(
		frappe.db.get_values(
			"Singles", {"doctype": SETTINGS_DOCTYPE}, "field", order_by=None, pluck=True
		)
		or []
	)


def apply_defaults(only_missing: bool = False):
	"""Write DEFAULT_SETTINGS into the Single doc.

	`only_missing` fills only fields that have never been stored, which is what a
	migration wants. It deliberately keys off the absence of a `tabSingles` row
	rather than the loaded value: a newly added Check field reads back as 0, so
	testing the value would silently leave every new checkbox switched off,
	regardless of its declared default.
	"""
	if not frappe.db.exists("DocType", SETTINGS_DOCTYPE):
		return

	stored = get_stored_fieldnames() if only_missing else set()

	doc = frappe.get_doc(SETTINGS_DOCTYPE)
	changed = False

	for fieldname, default in {**DEFAULT_SETTINGS, **CHANNEL_DEFAULTS}.items():
		if not doc.meta.has_field(fieldname):
			continue

		if only_missing:
			if fieldname in stored:
				continue
		elif doc.get(fieldname) not in (None, ""):
			continue

		if doc.get(fieldname) != default:
			doc.set(fieldname, default)
			changed = True

	if changed:
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.db.commit()
