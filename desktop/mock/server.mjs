// A stand-in for an ERPNext site with frappe_notification_alerts, for working on the
// companion without Frappe. Same endpoints and reply shapes as desktop.py.
//
//   npm run mock            then open http://localhost:8787
//
// State is in memory: restart the mock and paired apps get 401 and show "disconnected",
// which is also how you test revocation.

import { createServer } from "node:http";
import { randomBytes, createHash } from "node:crypto";

const PORT = Number(process.env.PORT || 8787);
const SITE = `http://localhost:${PORT}`;
const PREFIX = "/api/method/frappe_notification_alerts.desktop.";
const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const POLL_SECONDS = Number(process.env.POLL_SECONDS || 15);

const codes = new Map(); // code -> expires_at
const devices = new Map(); // token hash -> {name, device_name, platform, last_alert_id, last_check_in}
const alerts = []; // {id, created, title, message, doctype, name, popup, received_on}
let nextId = 1;
let showDetails = false;

const hash = (value) => createHash("sha256").update(value).digest("hex");
const now = () => new Date();

function newCode() {
  const bytes = randomBytes(8);
  const code = [...bytes].map((b) => ALPHABET[b % ALPHABET.length]).join("");
  codes.set(code, Date.now() + 300_000);
  return code;
}

function payload(alert) {
  const fresh = Date.now() - Date.parse(alert.created) <= 6 * 3600_000;
  const test = alert.event === "notification_alerts.test";
  return {
    id: alert.id,
    created: alert.created,
    event: alert.event,
    popup: alert.popup && fresh,
    notification: showDetails || test
      ? { title: alert.title, body: alert.message || "You have a new notification." }
      : { title: "ERPNext", body: "You have a new notification." },
    inbox: { title: alert.title, body: alert.message, doctype: alert.doctype, name: alert.name },
    url: alert.doctype ? `/app/${alert.doctype.toLowerCase().replace(/ /g, "-")}/${encodeURIComponent(alert.name)}` : "/app",
  };
}

function frappeError(res, status, excType, message) {
  // Shaped like Frappe: the app reads _server_messages.
  send(res, status, {
    exc_type: excType,
    _server_messages: JSON.stringify([JSON.stringify({ message })]),
  });
}

function send(res, status, body, type = "application/json") {
  res.writeHead(status, { "Content-Type": type });
  res.end(type === "application/json" ? JSON.stringify(body) : body);
}

function device(req, res) {
  const token = req.headers["x-nfa-device-token"] || "";
  const found = token.length >= 30 && devices.get(hash(token));
  if (!found) frappeError(res, 401, "AuthenticationError", "Desktop device is not connected.");
  return found;
}

function addAlert({ title, message = "", doctype = "", name = "", event = "frappe.notification.alert", created }) {
  const alert = {
    id: nextId++, created: created || now().toISOString(), event, title, message, doctype, name,
    popup: true, received_on: null,
  };
  alerts.push(alert);
  return alert;
}

const methods = {
  claim(form, req, res) {
    const code = String(form.get("code") || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
    const expires = codes.get(code);
    codes.delete(code);
    if (!expires || expires < Date.now()) {
      return frappeError(res, 401, "AuthenticationError",
        "This code has expired or was already used. Click Connect this computer again.");
    }
    const token = randomBytes(32).toString("base64url");
    const cursor = alerts.length ? alerts.at(-1).id : 0;
    const name = randomBytes(5).toString("hex");
    devices.set(hash(token), {
      name, device_name: form.get("device_name") || "Computer", platform: form.get("platform") || "",
      last_alert_id: cursor, last_check_in: now().toISOString(),
    });
    log(`paired ${form.get("device_name")} (${form.get("platform")}) as ${name}`);
    return { token, device: name, user: "demo@example.com", full_name: "Demo User", site: SITE, cursor, poll_seconds: POLL_SECONDS };
  },
  poll(form, req, res) {
    const dev = device(req, res);
    if (!dev) return;
    const after = Math.max(0, Number(form.get("after")) || 0);
    if (after > dev.last_alert_id) {
      for (const a of alerts) if (a.id > dev.last_alert_id && a.id <= after && !a.received_on) a.received_on = now().toISOString();
      dev.last_alert_id = after;
    }
    dev.last_check_in = now().toISOString();
    const rows = alerts.filter((a) => a.id > after).slice(0, 50);
    return {
      enabled: true,
      alerts: rows.map(payload),
      cursor: Math.max(after, ...rows.map((a) => a.id)),
      more: rows.length === 50,
      poll_seconds: POLL_SECONDS,
    };
  },
  recent(form, req, res) {
    if (!device(req, res)) return;
    return { alerts: alerts.slice(-20).reverse().map((a) => ({ ...payload(a), popup: false })) };
  },
  disconnect(form, req, res) {
    if (!device(req, res)) return;
    devices.delete(hash(req.headers["x-nfa-device-token"]));
    return { connected: false };
  },
};

const page = () => `<!doctype html><meta charset="utf-8"><title>Mock ERPNext</title>
<style>body{font:15px system-ui;max-width:640px;margin:32px auto;padding:0 16px}button{font:inherit;padding:6px 12px;margin:4px 4px 4px 0}
code{background:#eee;padding:2px 6px;border-radius:4px}li{margin:4px 0}</style>
<h1>Mock ERPNext</h1>
<p>Stands in for <code>/app/desktop-notifications</code>. Site: <code>${SITE}</code></p>
<p><button id=pair>Connect this computer</button> <span id=code></span></p>
<p><button data-send="po">Send PO alert</button><button data-send="burst">Send 5 alerts</button>
<button data-send="old">Send 2-day-old alert</button><button data-send="test">Send test</button>
<label><input type=checkbox id=details ${showDetails ? "checked" : ""}> Show details in pop-ups</label></p>
<h3>Devices</h3><ul id=devices></ul><h3>Alerts</h3><ul id=alerts></ul>
<script>
const post = (p, b={}) => fetch(p,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)}).then(r=>r.json());
pair.onclick = async () => { const r = await post("/mock/pair"); code.textContent = "Code " + r.code + " (opening the app…)"; location.href = r.link; };
document.querySelectorAll("[data-send]").forEach(b => b.onclick = () => post("/mock/send", {kind: b.dataset.send}).then(load));
details.onchange = () => post("/mock/details", {on: details.checked});
async function load() {
  const s = await (await fetch("/mock/state")).json();
  devices.replaceChildren(...s.devices.map(d => Object.assign(document.createElement("li"), {textContent: d.device_name + " · " + d.platform + " · last check-in " + d.last_check_in + " · received up to #" + d.last_alert_id})));
  alerts.replaceChildren(...s.alerts.slice().reverse().map(a => Object.assign(document.createElement("li"), {textContent: "#" + a.id + " " + a.title + " · " + (a.received_on ? "received" : "queued")})));
}
load(); setInterval(load, 3000);
</script>`;

function log(message) {
  console.log(`[mock] ${new Date().toLocaleTimeString()} ${message}`);
}

async function body(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return Buffer.concat(chunks).toString();
}

let poNumber = 1;
const nextPo = () => `PUR-ORD-2026-${String(poNumber++).padStart(5, "0")}`;

createServer(async (req, res) => {
  const url = new URL(req.url, SITE);
  const text = await body(req);
  try {
    if (req.method === "POST" && url.pathname.startsWith(PREFIX)) {
      const method = methods[url.pathname.slice(PREFIX.length)];
      if (!method) return frappeError(res, 404, "DoesNotExistError", "Not found");
      const result = method(new URLSearchParams(text), req, res);
      if (result !== undefined) send(res, 200, { message: result });
      return;
    }
    if (url.pathname === "/" || url.pathname === "/app/desktop-notifications") return send(res, 200, page(), "text/html");
    if (url.pathname === "/mock/state") return send(res, 200, { devices: [...devices.values()], alerts });
    if (url.pathname === "/mock/pair" && req.method === "POST") {
      const code = newCode();
      const link = `erpnext-alerts://pair?${new URLSearchParams({ site: SITE, code })}`;
      return send(res, 200, { code: `${code.slice(0, 4)}-${code.slice(4)}`, site: SITE, link });
    }
    if (url.pathname === "/mock/details" && req.method === "POST") {
      showDetails = Boolean(JSON.parse(text || "{}").on);
      return send(res, 200, { showDetails });
    }
    if (url.pathname === "/mock/send" && req.method === "POST") {
      const { kind } = JSON.parse(text || "{}");
      const po = () => { const name = nextPo(); return { title: `${name} is waiting for your approval`, doctype: "Purchase Order", name }; };
      if (kind === "burst") for (let i = 0; i < 5; i++) addAlert(po());
      else if (kind === "old") addAlert({ ...po(), created: new Date(Date.now() - 2 * 86400_000).toISOString() });
      else if (kind === "test") addAlert({ title: "Test notification", message: "Desktop notifications are working on this computer.", event: "notification_alerts.test" });
      else addAlert(po());
      log(`queued ${kind || "po"} alert(s); latest #${nextId - 1}`);
      return send(res, 200, { ok: true });
    }
    if (url.pathname.startsWith("/app")) {
      return send(res, 200, `<!doctype html><meta charset="utf-8"><h1>Mock ERPNext</h1><p>Opened <code>${url.pathname.replace(/[<>&"]/g, "")}</code></p>`, "text/html");
    }
    send(res, 404, { message: "Not found" });
  } catch (error) {
    send(res, 500, { exc_type: "Exception", exception: String(error) });
  }
}).listen(PORT, "127.0.0.1", () => log(`listening on ${SITE}  (open it in a browser)`));
