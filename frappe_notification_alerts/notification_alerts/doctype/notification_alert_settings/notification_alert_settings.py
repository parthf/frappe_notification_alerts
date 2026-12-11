# Copyright (c) 2026, Parth Fadadu
# License: MIT. See license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class NotificationAlertSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		always_colour_bell: DF.Check
		animate_only_when_visible: DF.Check
		animation_duration: DF.Float
		bell_icon_size: DF.Int
		bell_icon_style: DF.Literal["Solid", "Outline"]
		animation_interval: DF.Int
		animation_type: DF.Literal["Swing", "Slide", "Shake", "Bounce", "Pulse", "Glow", "Shake and Glow"]
		continuous_animation: DF.Check
		cross_tab_sound_dedupe: DF.Check
		custom_sound_url: DF.Data | None
		debug_logging: DF.Check
		enable_bell_animation: DF.Check
		enable_login_attention: DF.Check
		enable_sound: DF.Check
		enabled: DF.Check
		highlight_bell_background: DF.Check
		highlight_style: DF.Literal["Pulsing", "Static"]
		login_attention_duration: DF.Int
		max_count_display: DF.Int
		play_sound_on_login: DF.Check
		refresh_interval: DF.Int
		respect_user_mute: DF.Check
		show_unread_count: DF.Check
		sound_throttle_seconds: DF.Int
		sound_volume: DF.Float
		update_page_title: DF.Check

	# end: auto-generated types

	def validate(self):
		if flt(self.sound_volume) < 0 or flt(self.sound_volume) > 1:
			frappe.throw(_("Sound Volume must be between 0 and 1."))

		if flt(self.animation_duration) <= 0:
			self.animation_duration = 2.0

		if cint(self.refresh_interval) and cint(self.refresh_interval) < 15:
			self.refresh_interval = 15

		if cint(self.max_count_display) < 1:
			self.max_count_display = 99

		# Matches the clamp the client applies, so the form shows what is used.
		size = cint(self.bell_icon_size) or 20
		self.bell_icon_size = max(12, min(32, size))

		self.validate_browser_push()
		self.validate_desktop()

	def validate_browser_push(self):
		from frappe_notification_alerts.web_push import CONTACT

		self.push_delivery_mode = self.push_delivery_mode or "Only enabled rules"
		if self.push_contact and not CONTACT.fullmatch(self.push_contact):
			frappe.throw(_("VAPID contact must be a mailto: address."))
		if cint(self.push_enabled) and not (
			self.push_contact and self.push_vapid_public_key and self.push_vapid_private_key
		):
			frappe.throw(_("Browser Push: set a contact address and generate keys before enabling it."))
		if self.push_icon and not re.fullmatch(r"/files/[A-Za-z0-9_.% -]+\.(png|jpe?g|webp)", self.push_icon, re.I):
			frappe.throw(_("Use a public PNG, JPG or WebP file uploaded to this site as the notification icon."))
		validate_rules(self.push_rules, _("Browser Push"))

	def validate_desktop(self):
		self.desktop_delivery_mode = self.desktop_delivery_mode or "Only enabled rules"
		validate_rules(self.desktop_rules, _("Desktop App"))
		if cint(self.desktop_poll_seconds) < 15:
			self.desktop_poll_seconds = 15
		if cint(self.desktop_retention_days) < 1:
			self.desktop_retention_days = 30
		for field in ("desktop_linux_download_url", "desktop_windows_download_url", "desktop_macos_download_url"):
			value = (self.get(field) or "").strip()
			if value and not value.startswith(("https://", "/files/", "/assets/")):
				frappe.throw(_("Download links must be https:// URLs or files on this site."))

	def on_update(self):
		"""Push new settings to every open Desk session immediately."""
		from frappe_notification_alerts.api import EVENT_SETTINGS, get_settings

		frappe.publish_realtime(EVENT_SETTINGS, {"settings": get_settings()}, after_commit=True)


def validate_rules(rules, channel_label):
	"""Shared by the Browser Push and Desktop App rule tables."""
	from frappe_notification_alerts.web_push import validate_event

	seen = set()
	for row in rules:
		if row.target == "DocType":
			if not row.document_type:
				frappe.throw(_("{0}: choose a DocType for each DocType rule.").format(channel_label))
			row.event_key = ""
			target = (row.target, row.document_type)
		elif row.target == "Event":
			try:
				validate_event(row.event_key)
			except ValueError as error:
				frappe.throw(f"{channel_label}: {error}")
			row.document_type = ""
			target = (row.target, row.event_key)
		elif row.target == "No DocType":
			row.document_type = row.event_key = ""
			target = (row.target, "")
		else:
			frappe.throw(_("{0}: invalid rule target.").format(channel_label))
		if target in seen:
			frappe.throw(_("{0}: each rule target can only appear once.").format(channel_label))
		seen.add(target)
