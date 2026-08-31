# Copyright (c) 2026, Parth Fadadu
# License: MIT. See license.txt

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

	def on_update(self):
		"""Push new settings to every open Desk session immediately."""
		from frappe_notification_alerts.api import EVENT_SETTINGS, get_settings

		frappe.publish_realtime(EVENT_SETTINGS, {"settings": get_settings()}, after_commit=True)
