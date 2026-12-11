// Drives the mock through the same calls the companion makes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";

const PORT = 18787;
const SITE = `http://127.0.0.1:${PORT}`;
const M = `${SITE}/api/method/frappe_notification_alerts.desktop.`;

const call = async (method, form = {}, token) => {
  const headers = { "Content-Type": "application/x-www-form-urlencoded" };
  if (token) headers["X-NFA-Device-Token"] = token;
  const res = await fetch(M + method, { method: "POST", headers, body: new URLSearchParams(form) });
  return { status: res.status, body: await res.json() };
};
const json = (path, body) => fetch(SITE + path, { method: "POST", body: JSON.stringify(body || {}) }).then((r) => r.json());

test("pair, receive, acknowledge, revoke", async (t) => {
  const server = spawn(process.execPath, [new URL("./server.mjs", import.meta.url).pathname], {
    env: { ...process.env, PORT: String(PORT) }, stdio: ["ignore", "pipe", "inherit"],
  });
  t.after(() => server.kill());
  await new Promise((resolve) => server.stdout.once("data", resolve));

  await json("/mock/send", { kind: "po" }); // before pairing: never delivered
  const { code } = await json("/mock/pair");
  const claimed = await call("claim", { code, device_name: "ci", platform: "Linux" });
  assert.equal(claimed.status, 200);
  const { token, cursor } = claimed.body.message;
  assert.equal(cursor, 1);
  assert.equal((await call("claim", { code })).status, 401, "codes are one-use");

  await json("/mock/send", { kind: "po" });
  await json("/mock/send", { kind: "old" });
  const polled = (await call("poll", { after: cursor }, token)).body.message;
  assert.deepEqual(polled.alerts.map((a) => [a.id, a.popup]), [[2, true], [3, false]]);
  assert.deepEqual(polled.alerts[0].notification, { title: "ERPNext", body: "You have a new notification." });
  assert.match(polled.alerts[0].url, /^\/app\/purchase-order\/PUR-ORD-/);

  await call("poll", { after: polled.cursor }, token);
  const state = await (await fetch(SITE + "/mock/state")).json();
  assert.deepEqual(state.alerts.map((a) => Boolean(a.received_on)), [false, true, true]);

  assert.equal((await call("disconnect", {}, token)).status, 200);
  const revoked = await call("poll", { after: 3 }, token);
  assert.equal(revoked.status, 401);
  assert.match(JSON.parse(JSON.parse(revoked.body._server_messages)[0]).message, /not connected/);
});
