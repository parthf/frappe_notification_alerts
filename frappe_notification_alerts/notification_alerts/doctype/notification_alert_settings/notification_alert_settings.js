// Copyright (c) 2026, Parth Fadadu
// License: MIT. See license.txt

frappe.ui.form.on("Notification Alert Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Preview Alert"), () => {
			if (!frappe.notification_alerts) {
				frappe.msgprint(__("Notification Alerts is not loaded on this page. Reload and try again."));
				return;
			}
			frappe.notification_alerts.preview({
				animation_type: frm.doc.animation_type,
				animation_duration: frm.doc.animation_duration,
				enable_bell_animation: frm.doc.enable_bell_animation,
				enable_sound: frm.doc.enable_sound,
				sound_volume: frm.doc.sound_volume,
				custom_sound_url: frm.doc.custom_sound_url,
			});
		});

		frm.set_intro(
			__(
				"These settings apply to every user on this site. Changes take effect in open Desk sessions immediately, without a reload."
			),
			"blue"
		);
	},
});
