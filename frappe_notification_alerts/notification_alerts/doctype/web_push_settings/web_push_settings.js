frappe.ui.form.on("Web Push Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Browser Device Settings"), () => frappe.set_route("notification-push"));
		frm.add_custom_button(__("Preview Generic Message"), () => {
			const dialog = new frappe.ui.Dialog({title: __("Notification Preview"), fields: [{fieldname: "preview", fieldtype: "HTML"}]});
			const wrapper = dialog.fields_dict.preview.$wrapper;
			$("<strong>").text(frm.doc.default_title || "ERPNext").appendTo(wrapper);
			$("<p>").text(frm.doc.default_message || __("You have a new notification.")).appendTo(wrapper);
			$("<small>").addClass("text-muted").text(__("Your device controls the final appearance.")).appendTo(wrapper);
			dialog.show();
		});
		if (frm.doc.enabled && !frm.is_new()) {
			frm.add_custom_button(__("Test My Devices"), async () => {
				await frappe.call("frappe_notification_alerts.web_push.send_test");
				frappe.show_alert(__("Test notification queued for your opted-in devices."));
			});
		}
		if (!frm.doc.vapid_public_key) {
			frm.add_custom_button(__("Generate Keys"), async () => {
				if (frm.is_dirty()) await frm.save();
				await frappe.call("frappe_notification_alerts.web_push.generate_keys");
				await frm.reload_doc();
			});
		}
	}
});
