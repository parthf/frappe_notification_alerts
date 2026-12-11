frappe.pages["desktop-notifications"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({
		parent: wrapper, title: __("Desktop Notifications"), single_column: true
	});
	// ?v= busts the browser cache when the app is upgraded (plain /assets paths are cached 12h).
	const version = frappe.boot.versions?.frappe_notification_alerts || "";
	frappe.require(`/assets/frappe_notification_alerts/js/desktop_connect.js?v=${version}`, () => {
		const stop = frappe.nfa_desktop.mount(page.main);
		$(wrapper).on("hide", stop);
	});
};
