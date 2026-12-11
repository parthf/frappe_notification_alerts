/* No fetch interception or caching of ERPNext documents. */
self.addEventListener("install", (event) => event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
	let data = {};
	try { data = event.data?.json() || {}; } catch { /* use a generic message */ }
	const text = (value, fallback, limit) => typeof value === "string" && value
		? value.slice(0, limit) : fallback;
	const icon = typeof data.icon === "string" && (/^\/files\/[A-Za-z0-9_.% -]+\.(png|jpe?g|webp)$/i.test(data.icon)
		|| data.icon === "/assets/frappe_notification_alerts/push/icon-192.png") ? data.icon : undefined;
	event.waitUntil(self.registration.showNotification(text(data.title, "ERPNext", 100), {
		body: text(data.body, "You have a new notification.", 300), icon,
		tag: typeof data.tag === "string" && /^nfa-[\w-]+$/.test(data.tag) ? data.tag : undefined,
		data: {url: data.url}
	}));
});

self.addEventListener("notificationclick", (event) => {
	event.notification.close();
	let target = new URL("/app", self.location.origin);
	try {
		const candidate = new URL(event.notification.data.url, self.location.origin);
		if (candidate.origin === target.origin && /^\/app(?:\/|$)/.test(candidate.pathname)) target = candidate;
	} catch { /* fall back to Desk */ }
	event.waitUntil(self.clients.openWindow(target.href));
});
