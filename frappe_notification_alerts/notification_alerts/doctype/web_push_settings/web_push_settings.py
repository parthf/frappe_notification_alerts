import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from frappe_notification_alerts.web_push import CONTACT, validate_event


class WebPushSettings(Document):
	def validate(self):
		if self.contact and not CONTACT.fullmatch(self.contact):
			frappe.throw(_("VAPID contact must be a mailto: address."))
		if cint(self.enabled) and not (self.contact and self.vapid_public_key and self.vapid_private_key):
			frappe.throw(_("Set a contact address and generate keys before enabling browser push."))
		if self.icon and not re.fullmatch(r"/files/[A-Za-z0-9_.% -]+\.(png|jpe?g|webp)", self.icon, re.I):
			frappe.throw(_("Use a public PNG, JPG or WebP file uploaded to this site as the notification icon."))
		validate_rules(self.rules)


def validate_rules(rules):
	seen = set()
	for row in rules:
		if row.target == "DocType":
			if not row.document_type:
				frappe.throw(_("Choose a DocType for each DocType rule."))
			row.event_key = ""
			target = (row.target, row.document_type)
		elif row.target == "Event":
			try:
				validate_event(row.event_key)
			except ValueError as error:
				frappe.throw(_(str(error)))
			row.document_type = ""
			target = (row.target, row.event_key)
		elif row.target == "No DocType":
			row.document_type = row.event_key = ""
			target = (row.target, "")
		else:
			frappe.throw(_("Invalid rule target."))
		if target in seen:
			frappe.throw(_("Each rule target can only appear once."))
		seen.add(target)
