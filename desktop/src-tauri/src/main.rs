// Hide the console window on Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api;
mod notify;
mod secret;
mod site;
mod store;

use serde::Serialize;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, State, WindowEvent};
use tauri_plugin_autostart::ManagerExt as _;
use tauri_plugin_deep_link::DeepLinkExt;
use tauri_plugin_opener::OpenerExt;

use api::{Api, ApiError};
use store::{Connection, Feed, InboxItem};

const DEFAULT_POLL: u64 = 15;
const MAX_BACKOFF: u64 = 300;
const BACKGROUND_ARG: &str = "--background";

#[derive(Debug, Clone, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum Status {
    NotConnected,
    Connecting,
    Connected { checked_at: u64 },
    Offline { message: String, retry_in: u64 },
    SiteDisabled,
    Error { message: String },
}

#[derive(Debug, Clone, Serialize)]
struct PendingPair {
    site: String,
    code: String,
}

struct Inner {
    connection: Option<Connection>,
    token: Option<String>,
    feed: Feed,
    status: Status,
    pending: Option<PendingPair>,
    poll_seconds: u64,
    /// Bumped on every connect/disconnect so a poll that started before can't apply stale results.
    generation: u64,
}

struct Shared {
    api: Api,
    inner: Mutex<Inner>,
    wake: tokio::sync::Notify,
    dir: PathBuf,
}

impl Shared {
    fn connection_file(&self) -> PathBuf {
        self.dir.join("connection.json")
    }
    fn feed_file(&self) -> PathBuf {
        self.dir.join("feed.json")
    }
    fn save_feed(&self, feed: &Feed) {
        if let Err(error) = store::write(&self.feed_file(), feed) {
            eprintln!("could not save feed state: {error}");
        }
    }
}

#[derive(Serialize)]
struct View {
    connection: Option<Connection>,
    status: Status,
    pending: Option<PendingPair>,
    inbox: Vec<InboxItem>,
    autostart: bool,
    version: &'static str,
}

fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

fn changed(app: &AppHandle) {
    let shared = app.state::<Shared>();
    let tooltip = {
        let inner = shared.inner.lock().unwrap();
        match (&inner.status, &inner.connection) {
            (Status::Connected { .. }, Some(c)) => format!("Notification Alerts — connected to {}", c.site),
            (Status::Offline { .. }, _) => "Notification Alerts — offline, retrying".to_string(),
            (Status::SiteDisabled, _) => "Notification Alerts — turned off on the site".to_string(),
            (_, None) => "Notification Alerts — not connected".to_string(),
            _ => "Notification Alerts".to_string(),
        }
    };
    if let Some(tray) = app.tray_by_id("main") {
        let _ = tray.set_tooltip(Some(tooltip));
    }
    let _ = app.emit("view-changed", ());
}

fn set_status(app: &AppHandle, status: Status) {
    app.state::<Shared>().inner.lock().unwrap().status = status;
    changed(app);
}

fn show_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

pub(crate) fn open_record(app: &AppHandle, path: &str) -> Result<(), String> {
    let site = app
        .state::<Shared>()
        .inner
        .lock()
        .unwrap()
        .connection
        .as_ref()
        .map(|c| c.site.clone())
        .ok_or("Not connected.")?;
    let url = site::record_url(&site, path).ok_or("That link is not an ERPNext page on your site.")?;
    app.opener().open_url(url, None::<&str>).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------------------
// Polling
// ---------------------------------------------------------------------------

async fn poller(app: AppHandle) {
    let mut failures: u32 = 0;
    loop {
        let shared = app.state::<Shared>();
        let snapshot = {
            let inner = shared.inner.lock().unwrap();
            inner
                .connection
                .clone()
                .zip(inner.token.clone())
                .map(|(c, t)| (c, t, inner.feed.cursor, inner.generation, inner.poll_seconds))
        };
        let Some((connection, token, cursor, generation, poll_seconds)) = snapshot else {
            shared.wake.notified().await;
            continue;
        };

        let delay = match shared.api.poll(&connection.site, &token, cursor).await {
            Ok(reply) => {
                failures = 0;
                let more = reply.more;
                let fresh = {
                    let mut inner = shared.inner.lock().unwrap();
                    if inner.generation != generation {
                        continue; // disconnected or re-paired while this request was in flight
                    }
                    inner.poll_seconds = reply.poll_seconds.max(DEFAULT_POLL);
                    inner.status = if reply.enabled {
                        Status::Connected { checked_at: now_ms() }
                    } else {
                        Status::SiteDisabled
                    };
                    let fresh = inner.feed.accept(reply.alerts, reply.cursor);
                    shared.save_feed(&inner.feed);
                    fresh
                };
                for alert in fresh.iter().filter(|a| a.popup) {
                    notify::show(&app, &alert.notification.title, &alert.notification.body, Some(alert.url.clone()));
                }
                changed(&app);
                if more {
                    0
                } else {
                    reply.poll_seconds.max(DEFAULT_POLL)
                }
            }
            Err(ApiError::Unauthorized(_)) => {
                forget(&app, generation).await;
                notify::show(
                    &app,
                    "Notification Alerts",
                    "This computer was disconnected from ERPNext. Open the app to connect it again.",
                    None,
                );
                continue;
            }
            Err(error) => {
                failures = failures.saturating_add(1);
                // 15s, 30s, 60s, 120s, then every 5 minutes until the site answers.
                let delay = (poll_seconds.max(DEFAULT_POLL) << (failures - 1).min(5)).min(MAX_BACKOFF);
                set_status(&app, Status::Offline { message: error.message(), retry_in: delay });
                delay
            }
        };
        if delay > 0 {
            tokio::select! {
                _ = tokio::time::sleep(Duration::from_secs(delay)) => {}
                _ = shared.wake.notified() => {}
            }
        }
    }
}

/// Drop the local connection, token and feed. Only if `generation` is still current.
async fn forget(app: &AppHandle, generation: u64) {
    let shared = app.state::<Shared>();
    let removed = {
        let mut inner = shared.inner.lock().unwrap();
        if inner.generation != generation {
            return;
        }
        inner.generation += 1;
        inner.token = None;
        inner.feed = Feed::default();
        inner.status = Status::NotConnected;
        inner.connection.take()
    };
    store::remove(&shared.connection_file());
    store::remove(&shared.feed_file());
    if let Some(connection) = removed {
        secret::delete(&connection).await;
    }
    changed(app);
}

// ---------------------------------------------------------------------------
// Commands for the window
// ---------------------------------------------------------------------------

#[tauri::command]
fn get_view(app: AppHandle, shared: State<'_, Shared>) -> View {
    let inner = shared.inner.lock().unwrap();
    View {
        connection: inner.connection.clone(),
        status: inner.status.clone(),
        pending: inner.pending.clone(),
        inbox: inner.feed.inbox.iter().cloned().collect(),
        autostart: app.autolaunch().is_enabled().unwrap_or(false),
        version: env!("CARGO_PKG_VERSION"),
    }
}

/// Connect with a code: from a pairing link (after the person clicked Connect) or typed in.
#[tauri::command]
async fn connect(app: AppHandle, site: String, code: String) -> Result<(), String> {
    let site = site::normalise(&site)?;
    let code = site::normalise_code(&code).ok_or("The code has 8 letters and numbers, like ABCD-EFGH.")?;
    let shared = app.state::<Shared>();
    let previous = {
        let mut inner = shared.inner.lock().unwrap();
        inner.pending = None;
        inner.status = Status::Connecting;
        (inner.connection.clone(), inner.token.clone())
    };
    changed(&app);

    let device_name = gethostname::gethostname().to_string_lossy().to_string();
    let claim = match shared.api.claim(&site, &code, &device_name).await {
        Ok(claim) => claim,
        Err(error) => {
            let status = if previous.0.is_some() { Status::Connected { checked_at: now_ms() } } else { Status::NotConnected };
            set_status(&app, status);
            return Err(error.message());
        }
    };
    let connection = Connection { site: site.clone(), device: claim.device, user: claim.user, full_name: claim.full_name };
    if let Err(error) = secret::save(&connection, &claim.token).await {
        // Without a safe place for the token we must not keep the device: undo it server-side.
        let _ = shared.api.disconnect(&site, &claim.token).await;
        set_status(&app, Status::Error { message: error.clone() });
        return Err(error);
    }

    // Replace any previous connection (e.g. moving to another site): revoke it, best effort.
    if let (Some(old), Some(old_token)) = (previous.0, previous.1) {
        let _ = shared.api.disconnect(&old.site, &old_token).await;
        if old != connection {
            secret::delete(&old).await;
        }
    }
    let feed = Feed::fresh(claim.cursor);
    {
        let mut inner = shared.inner.lock().unwrap();
        inner.generation += 1;
        inner.connection = Some(connection.clone());
        inner.token = Some(claim.token.clone());
        inner.feed = feed.clone();
        inner.poll_seconds = claim.poll_seconds.max(DEFAULT_POLL);
        inner.status = Status::Connected { checked_at: now_ms() };
    }
    if let Err(error) = store::write(&shared.connection_file(), &connection) {
        eprintln!("could not save connection: {error}");
    }
    shared.save_feed(&feed);

    // Fill the inbox with recent history (no pop-ups), then start polling.
    if let Ok(recent) = shared.api.recent(&site, &claim.token).await {
        let mut inner = shared.inner.lock().unwrap();
        inner.feed.merge_recent(&recent.alerts);
        shared.save_feed(&inner.feed);
    }
    shared.wake.notify_one();
    notify::show(
        &app,
        "Notification Alerts is connected",
        "ERPNext notifications will appear like this, even when the browser is closed.",
        None,
    );
    changed(&app);
    Ok(())
}

#[tauri::command]
fn cancel_pairing(app: AppHandle, shared: State<'_, Shared>) {
    shared.inner.lock().unwrap().pending = None;
    changed(&app);
}

#[tauri::command]
async fn disconnect(app: AppHandle) -> Result<(), String> {
    let shared = app.state::<Shared>();
    let (connection, token, generation) = {
        let inner = shared.inner.lock().unwrap();
        (inner.connection.clone(), inner.token.clone(), inner.generation)
    };
    if let (Some(connection), Some(token)) = (connection, token) {
        // Best effort: if offline, the device stays listed in ERPNext until removed there.
        let _ = shared.api.disconnect(&connection.site, &token).await;
    }
    forget(&app, generation).await;
    Ok(())
}

#[tauri::command]
fn check_now(shared: State<'_, Shared>) {
    shared.wake.notify_one();
}

#[tauri::command]
fn open_in_erpnext(app: AppHandle, url: String) -> Result<(), String> {
    open_record(&app, &url)
}

#[tauri::command]
fn set_autostart(app: AppHandle, enabled: bool) -> Result<bool, String> {
    let launcher = app.autolaunch();
    let result = if enabled { launcher.enable() } else { launcher.disable() };
    result.map_err(|e| format!("Could not change start-at-login: {e}"))?;
    changed(&app);
    Ok(launcher.is_enabled().unwrap_or(enabled))
}

#[tauri::command]
fn quit(app: AppHandle) {
    app.exit(0);
}

// ---------------------------------------------------------------------------
// Pairing links
// ---------------------------------------------------------------------------

fn handle_link(app: &AppHandle, link: &url::Url) {
    // Never pair silently: any web page can fire this link, so the person confirms the site.
    if let Some((site, code)) = site::parse_pair_link(link) {
        app.state::<Shared>().inner.lock().unwrap().pending = Some(PendingPair { site, code });
        changed(app);
    }
    show_window(app);
}

// ---------------------------------------------------------------------------
// Startup
// ---------------------------------------------------------------------------

async fn restore(app: AppHandle) {
    let shared = app.state::<Shared>();
    let Some(connection) = store::read::<Connection>(&shared.connection_file()) else {
        set_status(&app, Status::NotConnected);
        return;
    };
    match secret::load(&connection).await {
        Some(token) => {
            let feed = store::read::<Feed>(&shared.feed_file()).unwrap_or_default();
            {
                let mut inner = shared.inner.lock().unwrap();
                inner.connection = Some(connection);
                inner.token = Some(token);
                inner.feed = feed;
                inner.status = Status::Connecting;
            }
            shared.wake.notify_one();
            changed(&app);
        }
        None => {
            // Keyring locked or cleared: ask to connect again rather than fail silently.
            store::remove(&shared.connection_file());
            store::remove(&shared.feed_file());
            set_status(
                &app,
                Status::Error { message: "This computer needs to be connected again (its saved key was not found).".into() },
            );
        }
    }
}

fn build_tray(app: &tauri::App) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open Notification Alerts", true, None::<&str>)?;
    let check = MenuItem::with_id(app, "check", "Check now", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &check, &quit])?;
    let mut tray = TrayIconBuilder::with_id("main")
        .tooltip("Notification Alerts")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "open" => show_window(app),
            "check" => app.state::<Shared>().wake.notify_one(),
            "quit" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show_window(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?;
    Ok(())
}

/// When started from a terminal inside a Snap app (e.g. VS Code installed as a Snap), the
/// environment points GTK at that Snap's own GTK modules and settings schemas. They don't
/// match the host desktop and crash GTK at startup (seen on Ubuntu 26.04: "Settings schema
/// ... does not contain a key named 'antialiasing'"). This app is not a Snap, so restore the
/// host's values. Must run before GTK initialises, while the process is single-threaded.
///
/// Detection does not rely on SNAP_NAME (VS Code's terminal does not always export it):
/// a variable is restored from its `<NAME>_*_SNAP_ORIG` copy when one exists, or dropped when
/// it points into /snap/.
#[cfg(target_os = "linux")]
fn drop_inherited_snap_environment() {
    use std::env;
    if env::var("SNAP_NAME").is_ok_and(|name| name == env!("CARGO_PKG_NAME")) {
        return; // we are the Snap: these paths are ours
    }
    const NAMES: [&str; 11] = [
        "GSETTINGS_SCHEMA_DIR", "GTK_PATH", "GTK_EXE_PREFIX", "GTK_IM_MODULE_FILE", "GIO_MODULE_DIR",
        "GDK_PIXBUF_MODULE_FILE", "GDK_PIXBUF_MODULEDIR", "LOCPATH", "GDK_BACKEND", "XDG_DATA_DIRS",
        "XDG_CONFIG_DIRS",
    ];
    let saved: Vec<(String, String)> = env::vars().filter(|(key, _)| key.ends_with("_SNAP_ORIG")).collect();
    for name in NAMES {
        let prefix = format!("{name}_");
        let original = saved.iter().find(|(key, _)| key.starts_with(&prefix)).map(|(_, value)| value);
        match original {
            Some(value) if !value.is_empty() => env::set_var(name, value),
            Some(_) => env::remove_var(name),
            None if env::var(name).is_ok_and(|value| value.contains("/snap/")) => env::remove_var(name),
            None => {}
        }
    }
}

fn main() {
    #[cfg(target_os = "linux")]
    drop_inherited_snap_environment();

    let mut builder = tauri::Builder::default();
    // Must be first: a second launch (or a pairing link) is handed to the running app.
    builder = builder.plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
        if !argv.iter().any(|a| a == BACKGROUND_ARG) {
            show_window(app);
        }
    }));
    builder
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            Some(vec![BACKGROUND_ARG]),
        ))
        .invoke_handler(tauri::generate_handler![
            get_view,
            connect,
            cancel_pairing,
            disconnect,
            check_now,
            open_in_erpnext,
            set_autostart,
            quit
        ])
        .setup(|app| {
            let dir = app.path().app_data_dir()?;
            app.manage(Shared {
                api: Api::new(),
                inner: Mutex::new(Inner {
                    connection: None,
                    token: None,
                    feed: Feed::default(),
                    status: Status::Connecting,
                    pending: None,
                    poll_seconds: DEFAULT_POLL,
                    generation: 0,
                }),
                wake: tokio::sync::Notify::new(),
                dir,
            });
            build_tray(app)?;

            // AppImage and dev builds on Linux (and dev on Windows) register the scheme at runtime;
            // installed .deb/.msi/.dmg builds register it at install time.
            #[cfg(any(target_os = "linux", all(debug_assertions, windows)))]
            {
                if let Err(error) = app.deep_link().register_all() {
                    eprintln!("could not register erpnext-alerts:// links: {error}");
                }
            }
            let handle = app.handle().clone();
            app.deep_link().on_open_url(move |event| {
                for link in event.urls() {
                    handle_link(&handle, &link);
                }
            });
            if let Ok(Some(links)) = app.deep_link().get_current() {
                for link in links {
                    handle_link(app.handle(), &link);
                }
            }

            let handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                restore(handle.clone()).await;
                poller(handle).await;
            });
            if !std::env::args().any(|a| a == BACKGROUND_ARG) {
                show_window(app.handle());
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window keeps the app running in the tray; Quit is in the tray menu.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running Notification Alerts");
}
