frappe.pages["notification-push"].on_page_load = async (wrapper) => {
	const page = frappe.ui.make_app_page({
		parent: wrapper, title: __("Browser Notifications"), single_column: true
	});
	const panel = $("<div>").addClass("p-4 border rounded").appendTo(page.main);
	const status = $("<p>").attr("role", "status").appendTo(panel);
	const actions = $("<div>").addClass("d-flex flex-wrap").appendTo(panel);
	const enable = $("<button type='button'>").addClass("btn btn-primary mr-2").text(__("Enable on this device")).appendTo(actions);
	const disable = $("<button type='button'>").addClass("btn btn-default mr-2").text(__("Disable on this device")).appendTo(actions);
	const revoke = $("<button type='button'>").addClass("btn btn-default").text(__("Disable on all my devices")).appendTo(actions);
	$("<p>").addClass("text-muted mt-3").text(__(
		"On iPhone or iPad, add ERPNext to your Home Screen, open it from there, and then enable notifications."
	)).appendTo(panel);
	const base = "/assets/frappe_notification_alerts/push/";
	const rpc = async (method, args = {}, type = "POST") => (await frappe.call({
		method: "frappe_notification_alerts.web_push." + method, args, type
	})).message;

	let registration;
	let config;
	let busy = false;
	let supported = window.isSecureContext && "serviceWorker" in navigator
		&& "PushManager" in window && "Notification" in window;

	const refresh = async () => {
		const existing = registration && await registration.pushManager.getSubscription();
		const subscribed = existing && (await rpc("device_status", {endpoint: existing.endpoint})).subscribed;
		status.text(subscribed && config.enabled && Notification.permission === "granted"
			? __("Enabled on this device.")
			: (!config.enabled ? __("Browser notifications are disabled for this site.")
				: (!supported ? __("This browser or context does not support Web Push.")
					: __("Not enabled on this device."))));
		enable.prop("disabled", !supported || !config.enabled || Boolean(subscribed && Notification.permission === "granted"));
		disable.prop("disabled", !existing);
		revoke.prop("disabled", false);
	};

	const perform = (fn) => async () => {
		if (busy) return;
		busy = true;
		enable.prop("disabled", true); disable.prop("disabled", true); revoke.prop("disabled", true);
		try {
			await fn();
			await refresh();
		} catch {
			try { await refresh(); } catch { /* retain disabled controls on a server failure */ }
			status.text(__("Could not update browser notifications. Check browser permission and try again."));
		} finally {
			busy = false;
		}
	};

	enable.on("click", perform(async () => {
		// Safari requires the permission request to come directly from a user click.
		if (await Notification.requestPermission() !== "granted") {
			throw new Error("Notification permission not granted");
		}
		let sub = await registration.pushManager.getSubscription();
		if (sub && !(await rpc("device_status", {endpoint: sub.endpoint})).subscribed) {
			await sub.unsubscribe();
			sub = null;
		}
		if (!sub) {
			const padded = config.public_key.replace(/-/g, "+").replace(/_/g, "/")
				.padEnd(Math.ceil(config.public_key.length / 4) * 4, "=");
			sub = await registration.pushManager.subscribe({
				userVisibleOnly: true, applicationServerKey: Uint8Array.from(atob(padded), (ch) => ch.charCodeAt(0))
			});
		}
		await rpc("subscribe", {subscription: JSON.stringify(sub.toJSON())});
	}));

	disable.on("click", perform(async () => {
		const sub = await registration.pushManager.getSubscription();
		if (!sub) return;
		await sub.unsubscribe();
		await rpc("unsubscribe", {endpoint: sub.endpoint});
	}));

	revoke.on("click", () => frappe.confirm(__("Disable Web Push on every device linked to your account?"), perform(async () => {
		await rpc("unsubscribe", {all_devices: 1});
		const sub = registration && await registration.pushManager.getSubscription();
		if (sub) await sub.unsubscribe();
	})));

	for (const button of [enable, disable, revoke]) button.prop("disabled", true);
	status.text(__("Loading notification settings…"));
	try {
		config = await rpc("device_config", {}, "GET");
		if (config.enabled && !document.querySelector('link[rel="manifest"]')) {
			const manifest = document.createElement("link");
			manifest.rel = "manifest";
			manifest.href = base + "manifest.webmanifest";
			document.head.appendChild(manifest);
		}
		if (supported) {
			registration = await navigator.serviceWorker.getRegistration(base);
			// getRegistration() may return an unrelated root-scoped worker. Never use it.
			if (registration?.scope !== new URL(base, location.origin).href) registration = undefined;
			if (!registration && config.enabled) registration = await navigator.serviceWorker.register(base + "worker.js", {scope: base});
			if (registration && !registration.active) {
				const pending = registration.installing || registration.waiting;
				if (pending) await new Promise((resolve, reject) => {
					const timer = setTimeout(() => reject(new Error("Worker did not activate")), 10000);
					const check = () => {
						if (!["activated", "redundant"].includes(pending.state)) return;
						clearTimeout(timer);
						pending.removeEventListener("statechange", check);
						if (pending.state === "activated") resolve(); else reject(new Error("Worker did not activate"));
					};
					pending.addEventListener("statechange", check);
					check();
				});
			}
		}
		await refresh();
	} catch {
		status.text(__("Browser notification setup could not load. Check HTTPS and try reloading."));
		revoke.prop("disabled", false);
	}
};
