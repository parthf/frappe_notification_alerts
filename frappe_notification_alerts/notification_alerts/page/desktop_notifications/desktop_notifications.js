frappe.pages["desktop-notifications"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({
		parent: wrapper, title: __("Desktop Notifications"), single_column: true
	});
	// No ?v= here: frappe.require reads the file type from the URL's end and adds its own version.
	frappe.require("/assets/frappe_notification_alerts/js/desktop_connect.js", () => {
		const stop = frappe.nfa_desktop.mount(page.main);
		$(wrapper).on("hide", stop);
	});
};
