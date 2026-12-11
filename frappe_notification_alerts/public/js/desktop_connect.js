// "Install the desktop app / Connect this computer / My connected computers" panel.
// Shared by the Desktop Notifications page and the Desktop App tab of Notification Alert
// Settings, so both always behave the same. Loaded on demand with frappe.require.
frappe.provide("frappe.nfa_desktop");

/**
 * Render the panel into `container`. Returns a function that stops any pairing timer.
 * @param {HTMLElement|jQuery} container
 * @param {{in_settings?: boolean}} [options]
 */
frappe.nfa_desktop.mount = (container, {in_settings = false} = {}) => {
	const rpc = async (method, args = {}, type = "POST") => (await frappe.call({
		method: "frappe_notification_alerts.desktop." + method, args, type
	})).message;
	const root = $("<div>").addClass("nfa-desktop").css({maxWidth: "760px"}).appendTo($(container).empty());
	const card = (title) => {
		const box = $("<div>").addClass("p-4 mb-4 border rounded").appendTo(root);
		$("<h5>").addClass("mb-3").text(title).appendTo(box);
		return box;
	};
	const os = (() => {
		const ua = (navigator.userAgentData?.platform || navigator.userAgent || "").toLowerCase();
		if (ua.includes("win")) return "windows";
		if (ua.includes("mac")) return "macos";
		return "linux";
	})();
	const osLabel = {linux: __("Ubuntu / Linux"), windows: __("Windows"), macos: __("macOS")};
	let pairing = null;

	const render = async () => {
		root.empty();
		let state;
		try {
			state = await rpc("page_state", {}, "GET");
		} catch {
			$("<p>").addClass("text-danger").text(__("Could not load desktop notification settings.")).appendTo(root);
			return;
		}
		if (!state.enabled) {
			const box = card(__("Desktop notifications are off"));
			$("<p>").text(__("Your administrator has not enabled desktop notifications for this site yet.")).appendTo(box);
			if (state.is_manager && in_settings) {
				$("<p>").addClass("text-muted").text(__("Tick Enable Desktop App above and save, then connect your computer here.")).appendTo(box);
			} else if (state.is_manager) {
				$("<button type='button'>").addClass("btn btn-primary btn-sm")
					.text(__("Open Notification Alert Settings"))
					.on("click", () => frappe.set_route("Form", "Notification Alert Settings")).appendTo(box);
			}
			return;
		}

		// Step 1: download
		const download = card(__("1. Install the desktop app"));
		$("<p>").addClass("text-muted").text(__(
			"The app shows ERPNext alerts as system notifications, even when the browser is closed."
		)).appendTo(download);
		const primary = state.downloads[os];
		if (primary) {
			$("<a>").addClass("btn btn-primary btn-sm mr-2").attr({href: primary, rel: "noopener"})
				.text(__("Download for {0}", [osLabel[os]])).appendTo(download);
		} else {
			$("<p>").text(__("A download for {0} has not been published yet. Ask your administrator.", [osLabel[os]])).appendTo(download);
		}
		const others = Object.keys(osLabel).filter((key) => key !== os && state.downloads[key]);
		if (others.length) {
			const line = $("<div>").addClass("mt-2 small text-muted").text(__("Other systems:") + " ").appendTo(download);
			others.forEach((key, i) => {
				if (i) line.append(" · ");
				$("<a>").attr({href: state.downloads[key], rel: "noopener"}).text(osLabel[key]).appendTo(line);
			});
		}

		// Step 2: connect
		const connect = card(__("2. Connect this computer"));
		$("<p>").addClass("text-muted").text(__(
			"Open the app once, then click Connect. Your ERPNext login approves the computer; no keys or site address to copy."
		)).appendTo(connect);
		const connectBtn = $("<button type='button'>").addClass("btn btn-primary btn-sm")
			.text(__("Connect this computer")).appendTo(connect);
		const pairBox = $("<div>").addClass("mt-3").attr("role", "status").appendTo(connect);
		if (state.devices.length >= state.device_limit) {
			connectBtn.prop("disabled", true);
			pairBox.text(__("You have reached the limit of {0} computers. Disconnect one below first.", [state.device_limit]));
		}
		connectBtn.on("click", async () => {
			connectBtn.prop("disabled", true);
			try {
				startPairing(await rpc("start_pairing"), pairBox, connectBtn);
			} catch {
				connectBtn.prop("disabled", false);
			}
		});

		// Devices
		const devices = card(__("My connected computers"));
		if (!state.devices.length) {
			$("<p>").addClass("text-muted").text(__("No computers connected yet.")).appendTo(devices);
		} else {
			const table = $("<table>").addClass("table table-sm").appendTo(devices);
			$("<thead><tr></tr></thead>").appendTo(table).find("tr").append(
				[__("Computer"), __("Status"), __("Last seen"), ""].map((h) => $("<th>").text(h))
			);
			const body = $("<tbody>").appendTo(table);
			for (const d of state.devices) {
				const row = $("<tr>").appendTo(body);
				$("<td>").append($("<div>").text(d.device_name))
					.append($("<small>").addClass("text-muted").text([d.platform, d.app_version && "v" + d.app_version].filter(Boolean).join(" · ")))
					.appendTo(row);
				$("<td>").append($("<span>").addClass("indicator-pill " + (d.online ? "green" : "gray"))
					.text(d.online ? __("Connected") : __("Not checking in"))).appendTo(row);
				$("<td>").text(d.last_check_in ? frappe.datetime.comment_when(d.last_check_in, true) : __("Never")).appendTo(row);
				$("<td>").addClass("text-right").append(
					$("<button type='button'>").addClass("btn btn-xs btn-default").text(__("Disconnect"))
						.on("click", () => frappe.confirm(
							__("Disconnect {0}? It will stop receiving notifications immediately.", [frappe.utils.escape_html(d.device_name)]),
							async () => { await rpc("revoke", {device: d.name}); render(); }
						))
				).appendTo(row);
			}
			$("<button type='button'>").addClass("btn btn-default btn-sm").text(__("Send a test notification"))
				.on("click", async () => {
					await rpc("send_test");
					frappe.show_alert({message: __("Test sent. It should appear within {0} seconds.", [15]), indicator: "green"});
				}).appendTo(devices);
			$("<p>").addClass("text-muted small mt-2").text(__(
				"“Not checking in” means the app is closed, the computer is asleep or offline. Alerts wait and arrive when it reconnects."
			)).appendTo(devices);
		}

		// Duplicate pop-ups
		if (state.has_browser_push && state.devices.length) {
			const prefs = card(__("Avoid double pop-ups"));
			$("<p>").addClass("text-muted").text(__(
				"You also have Browser Notifications enabled. Choose which one pops up. The bell and the app inbox always keep a copy."
			)).appendTo(prefs);
			const select = $("<select>").addClass("form-control form-control-sm").css({maxWidth: "320px"}).appendTo(prefs);
			for (const [value, label] of [
				["Desktop", __("Desktop app only (recommended)")],
				["Browser", __("Browser only")],
				["Both", __("Both")],
			]) {
				$("<option>").val(value).text(label).prop("selected", state.popup_channel === value).appendTo(select);
			}
			select.on("change", async () => {
				await rpc("set_popup_channel", {channel: select.val()});
				frappe.show_alert({message: __("Saved"), indicator: "green"});
			});
		}
	};

	const startPairing = (info, box, button) => {
		if (pairing) clearInterval(pairing);
		box.empty();
		$("<p>").text(__("Opening the desktop app… If your browser asks, allow it to open Notification Alerts.")).appendTo(box);
		// Hand the one-use code to the app through its registered link.
		window.location.href = info.link;
		const manual = $("<div>").addClass("p-3 bg-light rounded").appendTo(box);
		$("<div>").addClass("small text-muted").text(__("App didn't open? In the app choose “Enter code”, then type:")).appendTo(manual);
		$("<div>").addClass("mt-1").append($("<span>").addClass("text-muted").text(__("Site") + ": "))
			.append($("<code>").text(info.site)).appendTo(manual);
		$("<div>").append($("<span>").addClass("text-muted").text(__("Code") + ": "))
			.append($("<code>").css({fontSize: "1.3em", letterSpacing: "2px"}).text(info.code)).appendTo(manual);
		const timer = $("<div>").addClass("small text-muted mt-2").appendTo(manual);
		const until = Date.now() + info.expires_in * 1000;
		let checking = false;
		pairing = setInterval(async () => {
			const left = Math.round((until - Date.now()) / 1000);
			if (left <= 0) {
				clearInterval(pairing);
				box.empty().text(__("The code expired. Click Connect this computer to try again."));
				button.prop("disabled", false);
				return;
			}
			timer.text(__("Waiting for the app… code expires in {0}s", [left]));
			if (checking) return;
			checking = true;
			try {
				const status = await rpc("pairing_status", {code: info.code}, "GET");
				if (status.connected) {
					clearInterval(pairing);
					frappe.show_alert({message: __("{0} is connected.", [status.device_name]), indicator: "green"});
					render();
				}
			} catch {
				/* keep waiting */
			} finally {
				checking = false;
			}
		}, 2000);
	};

	render();
	return () => pairing && clearInterval(pairing);
};
