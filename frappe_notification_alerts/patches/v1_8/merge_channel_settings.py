"""Move Web Push Settings and Desktop Notification Settings into the tabs of
Notification Alert Settings.

Runs post_model_sync: the new fields exist, and the old Singles' rows (tabSingles,
__Auth, child rules) are still there. Frappe removes the old DocType records afterwards
as orphans; this patch deletes their leftover values, including the old private key copy.
"""

import frappe
from frappe.utils.password import get_decrypted_password

from frappe_notification_alerts.channel_settings import SETTINGS

OLD = {
	"Web Push Settings": ("push", {
		"enabled": "push_enabled", "delivery_mode": "push_delivery_mode", "contact": "push_contact",
		"vapid_public_key": "push_vapid_public_key", "default_title": "push_default_title",
		"default_message": "push_default_message", "show_details": "push_show_details", "icon": "push_icon",
	}),
	"Desktop Notification Settings": ("desktop", {
		"enabled": "desktop_enabled", "delivery_mode": "desktop_delivery_mode",
		"default_title": "desktop_default_title", "default_message": "desktop_default_message",
		"show_details": "desktop_show_details", "linux_download_url": "desktop_linux_download_url",
		"windows_download_url": "desktop_windows_download_url",
		"macos_download_url": "desktop_macos_download_url", "poll_seconds": "desktop_poll_seconds",
		"retention_days": "desktop_retention_days",
	}),
}
RULE_FIELDS = ["target", "document_type", "event_key", "mode", "title_override", "message_override"]


def execute():
	doc = frappe.get_doc(SETTINGS)
	moved = False
	for old, (prefix, fields) in OLD.items():
		values = frappe.db.get_singles_dict(old)
		rules = frappe.get_all(
			"Web Push Rule", filters={"parenttype": old, "parent": old, "parentfield": "rules"},
			fields=RULE_FIELDS, order_by="idx asc",
		)
		if not values and not rules:
			continue
		moved = True
		for source, target in fields.items():
			if values.get(source) not in (None, ""):
				doc.set(target, values[source])
		doc.set(f"{prefix}_rules", [])
		for row in rules:
			doc.append(f"{prefix}_rules", row)
		if prefix == "push":
			private = get_decrypted_password(old, old, "vapid_private_key", raise_exception=False)
			if private:
				doc.push_vapid_private_key = private

	if not moved:
		return
	doc.flags.ignore_permissions = True
	doc.flags.ignore_mandatory = True
	doc.save()

	for old in OLD:
		frappe.db.delete("Singles", {"doctype": old})
		frappe.db.delete("__Auth", {"doctype": old})
		frappe.db.delete("Web Push Rule", {"parenttype": old})
	frappe.clear_cache(doctype=SETTINGS)
