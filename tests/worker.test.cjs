const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {test} = require("node:test");
const vm = require("node:vm");

function worker() {
	const handlers = new Map();
	const seen = [];
	const opened = [];
	const self = {
		location: {origin: "https://erp.example.test"},
		addEventListener: (event, handler) => handlers.set(event, handler),
		registration: {showNotification: async (title, options) => seen.push({title, options})},
		clients: {openWindow: async (url) => opened.push(url)}
	};
	vm.runInNewContext(readFileSync("frappe_notification_alerts/public/push/worker.js", "utf8"), {self, URL});
	return {handlers, seen, opened};
}

test("service worker shows push without a Desk page", async () => {
	const {handlers, seen} = worker();
	let wait;
	handlers.get("push")({
		data: {json: () => ({title: "PO needs approval", body: "Open ERPNext", url: "/app/purchase-order/PO-1", tag: "nfa-x"})},
		waitUntil: (promise) => { wait = promise; }
	});
	await wait;
	assert.equal(seen[0].title, "PO needs approval");
	assert.equal(seen[0].options.tag, "nfa-x");
	assert.equal(seen[0].options.data.url, "/app/purchase-order/PO-1");
	assert.equal(handlers.has("fetch"), false);
});

test("malformed push uses generic copy", async () => {
	const {handlers, seen} = worker();
	let wait;
	handlers.get("push")({
		data: {json: () => { throw Error("bad JSON"); }},
		waitUntil: (promise) => { wait = promise; }
	});
	await wait;
	assert.equal(seen[0].title, "ERPNext");
});

test("click opens the record but refuses cross-origin and non-Desk URLs", async () => {
	const {handlers, opened} = worker();
	for (const url of ["/app/purchase-order/PO-1", "//outside.test/app", "/private/files/invoice.pdf"]) {
		let wait;
		handlers.get("notificationclick")({
			notification: {data: {url}, close() {}},
			waitUntil: (promise) => { wait = promise; }
		});
		await wait;
	}
	assert.deepEqual(opened, [
		"https://erp.example.test/app/purchase-order/PO-1",
		"https://erp.example.test/app",
		"https://erp.example.test/app",
	]);
});
