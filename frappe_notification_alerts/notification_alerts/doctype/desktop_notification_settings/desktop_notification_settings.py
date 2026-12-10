import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from frappe_notification_alerts.notification_alerts.doctype.web_push_settings.web_push_settings import (
	validate_rules,
)


class DesktopNotificationSettings(Document):
	def validate(self):
		validate_rules(self.rules)
		if cint(self.poll_seconds) and cint(self.poll_seconds) < 15:
			self.poll_seconds = 15
		if cint(self.retention_days) < 1:
			self.retention_days = 30
		for field in ("linux_download_url", "windows_download_url", "macos_download_url"):
			value = (self.get(field) or "").strip()
			if value and not value.startswith(("https://", "/files/", "/assets/")):
				frappe.throw(_("Download links must be https:// URLs or files on this site."))
