// Copyright (c) 2026, Parth Fadadu
// License: MIT. See license.txt

// One form, three tabs: Bell & Sound | Browser Push | Desktop App.
frappe.ui.form.on("Notification Alert Settings", {
	refresh(frm) {
		frm.set_intro(
			__(
				"Settings for every user on this site. Bell & Sound changes reach open Desk sessions immediately. Browser Push and the Desktop App are off until enabled in their tabs."
			),
			"blue"
		);
		add_bell_buttons(frm);
		add_push_buttons(frm);
		add_desktop_buttons(frm);
		mount_this_computer(frm);
	},
	desktop_enabled(frm) {
		// The panel reads the saved setting; refresh it once the switch is saved.
		frm.nfa_desktop_dirty = true;
	},
	after_save(frm) {
		if (frm.nfa_desktop_dirty) mount_this_computer(frm);
		frm.nfa_desktop_dirty = false;
	},
});

// Download + "Connect this computer" + my connected computers, the same panel staff see on
// the Desktop Notifications page.
function mount_this_computer(frm) {
	const wrapper = frm.fields_dict.desktop_my_computer?.$wrapper;
	if (!wrapper) return;
	frm.nfa_stop_pairing?.();
	// No ?v= here: frappe.require reads the file type from the URL's end and adds its own version.
	frappe.require("/assets/frappe_notification_alerts/js/desktop_connect.js", () => {
		frm.nfa_stop_pairing = frappe.nfa_desktop.mount(wrapper, {in_settings: true});
	});
}

function add_bell_buttons(frm) {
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
	}, __("Bell & Sound"));
}

function add_push_buttons(frm) {
	const group = __("Browser Push");
	if (!frm.doc.push_vapid_public_key) {
		frm.add_custom_button(__("Generate Keys"), async () => {
			if (frm.is_dirty()) await frm.save();
			await frappe.call("frappe_notification_alerts.web_push.generate_keys");
			await frm.reload_doc();
		}, group);
	}
	frm.add_custom_button(__("My Browser Devices"), () => frappe.set_route("notification-push"), group);
	frm.add_custom_button(__("Preview Generic Message"), () => {
		const dialog = new frappe.ui.Dialog({
			title: __("Notification Preview"), fields: [{fieldname: "preview", fieldtype: "HTML"}]
		});
		const wrapper = dialog.fields_dict.preview.$wrapper;
		$("<strong>").text(frm.doc.push_default_title || "ERPNext").appendTo(wrapper);
		$("<p>").text(frm.doc.push_default_message || __("You have a new notification.")).appendTo(wrapper);
		$("<small>").addClass("text-muted").text(__("Your device controls the final appearance.")).appendTo(wrapper);
		dialog.show();
	}, group);
	if (frm.doc.push_enabled && !frm.is_dirty()) {
		frm.add_custom_button(__("Test My Browser Devices"), async () => {
			await frappe.call("frappe_notification_alerts.web_push.send_test");
			frappe.show_alert(__("Test notification queued for your opted-in browsers."));
		}, group);
	}
}

function add_desktop_buttons(frm) {
	const group = __("Desktop App");
	frm.add_custom_button(__("My Computers"), () => frappe.set_route("desktop-notifications"), group);
	frm.add_custom_button(__("All Connected Computers"), () => frappe.set_route("List", "Desktop Device"), group);
	frm.add_custom_button(__("Desktop Alert Log"), () => frappe.set_route("List", "Desktop Alert"), group);
	frm.add_custom_button(__("Check Delivery for a User"), () => check_delivery_dialog(), group);
}

function check_delivery_dialog() {
	const dialog = new frappe.ui.Dialog({
		title: __("Check Desktop Delivery"),
		fields: [
			{fieldname: "user", fieldtype: "Link", options: "User", label: __("User"), reqd: 1},
			{fieldname: "document_type", fieldtype: "Link", options: "DocType", label: __("DocType")},
			{fieldname: "event_key", fieldtype: "Data", label: __("Event Key"),
				description: __("Leave empty for standard ERPNext alerts.")},
			{fieldname: "result", fieldtype: "HTML"},
		],
		primary_action_label: __("Check"),
		async primary_action(values) {
			const r = (await frappe.call({
				method: "frappe_notification_alerts.desktop.diagnose", type: "GET", args: values
			})).message;
			const esc = frappe.utils.escape_html;
			const ok = (v) => v ? "✅" : "❌";
			const lines = [
				`${ok(r.site_enabled)} ${__("Desktop App enabled for the site")}`,
				`${ok(r.user_enabled)} ${__("User is enabled")}`,
				`${ok(r.rule_allows)} ${__("Rules allow")} <code>${esc(r.event_key)}</code>`,
				`${ok(r.devices.length)} ${__("Connected computers")}: ${r.devices.length}`,
				...r.devices.map((d) => `&nbsp;&nbsp;${d.online ? "🟢" : "⚪"} ${esc(d.device_name)}
					(${esc(d.platform || "")}) · ${__("last check-in")} ${d.last_check_in ? frappe.datetime.comment_when(d.last_check_in) : __("never")}`),
				`${__("Pop-up choice")}: ${esc(r.popup_channel)}`,
				`<b>${__("Recent desktop alerts")}</b>`,
				...(r.recent_alerts.length ? r.recent_alerts.map((a) => `&nbsp;&nbsp;#${a.name} ${esc(a.title || a.event_key)} ·
					${a.received_on ? __("received") + " " + frappe.datetime.comment_when(a.received_on) : __("queued, not yet received")}`)
					: [__("None. If the rules allow and a computer is connected, check the event or DocType.")]),
			];
			dialog.fields_dict.result.$wrapper.html(`<div class="mt-3">${lines.join("<br>")}</div>`);
		},
	});
	dialog.show();
}
