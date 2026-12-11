// The window only renders state and forwards clicks. All network and storage is in Rust.
const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;
const $ = (id) => document.getElementById(id);
const OFFERED = "nfa.autostart_offered";

function showError(message) {
  $("error").textContent = message || "";
  $("error").hidden = !message;
}

async function run(button, fn) {
  if (button) button.disabled = true;
  showError("");
  try {
    await fn();
  } catch (error) {
    showError(String(error));
  } finally {
    if (button) button.disabled = false;
  }
}

function describe(status, connection) {
  switch (status.kind) {
    case "connected": return ["ok", "Connected · checked " + new Date(status.checked_at).toLocaleTimeString()];
    case "connecting": return ["warn", "Connecting…"];
    case "offline": return ["warn", `${status.message} Retrying in ${status.retry_in}s.`];
    case "site_disabled": return ["warn", "Desktop notifications are turned off on the ERPNext site."];
    case "error": return ["bad", status.message];
    default: return ["", connection ? "Not connected" : "Not connected yet"];
  }
}

function when(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const minutes = Math.round((Date.now() - date.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`;
  return date.toLocaleDateString();
}

function renderInbox(items) {
  const list = $("inbox");
  list.replaceChildren();
  $("inbox-empty").hidden = items.length > 0;
  for (const item of items) {
    const li = document.createElement("li");
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = item.title;
    li.append(title);
    if (item.body) {
      const body = document.createElement("div");
      body.className = "body";
      body.textContent = item.body;
      li.append(body);
    }
    const meta = document.createElement("div");
    meta.className = "meta";
    const info = document.createElement("span");
    info.textContent = [item.doctype && `${item.doctype} ${item.name}`, when(item.created)].filter(Boolean).join(" · ");
    const open = document.createElement("button");
    open.textContent = "Open in ERPNext";
    open.addEventListener("click", () => run(open, () => invoke("open_in_erpnext", { url: item.url })));
    meta.append(info, open);
    li.append(meta);
    list.append(li);
  }
}

async function render() {
  const view = await invoke("get_view");
  const [tone, text] = describe(view.status, view.connection);
  $("status").className = "status " + tone;
  $("status").textContent = text;
  $("version").textContent = "v" + view.version;

  $("confirm").hidden = !view.pending;
  if (view.pending) $("confirm-site").textContent = view.pending.site;

  const connected = Boolean(view.connection);
  $("setup").hidden = connected || Boolean(view.pending);
  $("connected").hidden = !connected;
  $("disconnect").hidden = !connected;
  $("autostart-row").hidden = !connected;
  $("autostart").checked = view.autostart;
  $("autostart-offer").hidden = !connected || view.autostart || localStorage.getItem(OFFERED) === "1";

  if (connected) {
    $("account-name").textContent = view.connection.full_name || view.connection.user;
    $("account-site").textContent = view.connection.site;
    renderInbox(view.inbox);
  }
}

$("confirm-yes").addEventListener("click", (e) => run(e.target, async () => {
  const view = await invoke("get_view");
  if (!view.pending) return;
  await invoke("connect", { site: view.pending.site, code: view.pending.code });
}));
$("confirm-no").addEventListener("click", () => invoke("cancel_pairing"));
$("manual-form").addEventListener("submit", (e) => {
  e.preventDefault();
  run(e.submitter, () => invoke("connect", { site: $("manual-site").value, code: $("manual-code").value }));
});
$("check").addEventListener("click", () => invoke("check_now"));
$("disconnect").addEventListener("click", (e) => {
  if (confirm("Disconnect this computer? It will stop receiving ERPNext notifications.")) {
    run(e.target, () => invoke("disconnect"));
  }
});
$("quit").addEventListener("click", () => {
  if (confirm("Quit? You won't get notifications until you open Notification Alerts again.")) invoke("quit");
});
$("autostart").addEventListener("change", (e) => run(null, () => invoke("set_autostart", { enabled: e.target.checked })));
$("autostart-yes").addEventListener("click", (e) => run(e.target, async () => {
  localStorage.setItem(OFFERED, "1");
  await invoke("set_autostart", { enabled: true });
}));
$("autostart-no").addEventListener("click", () => {
  localStorage.setItem(OFFERED, "1");
  render();
});

listen("view-changed", () => render().catch((error) => showError(String(error))));
render().catch((error) => showError(String(error)));
// Keep relative times fresh.
setInterval(() => render().catch(() => {}), 30000);
