frappe.ui.form.on("Desktop Notification Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Desktop Notifications Page"), () => frappe.set_route("desktop-notifications"));
		frm.add_custom_button(__("Check Delivery for a User"), () => {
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
					const ok = (v) => v ? "✅" : "❌";
					const lines = [
						`${ok(r.site_enabled)} ${__("Desktop notifications enabled for the site")}`,
						`${ok(r.user_enabled)} ${__("User is enabled")}`,
						`${ok(r.rule_allows)} ${__("Rules allow")} <code>${frappe.utils.escape_html(r.event_key)}</code>`,
						`${ok(r.devices.length)} ${__("Connected computers")}: ${r.devices.length}`,
						...r.devices.map((d) => `&nbsp;&nbsp;${d.online ? "🟢" : "⚪"} ${frappe.utils.escape_html(d.device_name)}
							(${frappe.utils.escape_html(d.platform || "")}) · ${__("last seen")} ${d.last_check_in ? frappe.datetime.comment_when(d.last_check_in) : __("never")}`),
						`${__("Pop-up choice")}: ${frappe.utils.escape_html(r.popup_channel)}`,
						`<b>${__("Recent desktop alerts")}</b>`,
						...(r.recent_alerts.length ? r.recent_alerts.map((a) => `&nbsp;&nbsp;#${a.name} ${frappe.utils.escape_html(a.title || a.event_key)} ·
							${a.received_on ? __("received") + " " + frappe.datetime.comment_when(a.received_on) : __("queued, not yet received")}`)
							: [__("None. If the rules allow and a computer is connected, check the event or DocType.")]),
					];
					dialog.fields_dict.result.$wrapper.html(`<div class="mt-3">${lines.join("<br>")}</div>`);
				},
			});
			dialog.show();
		});
	},
});
