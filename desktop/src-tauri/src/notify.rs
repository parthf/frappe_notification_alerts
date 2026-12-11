//! Native pop-ups.
//!
//! Linux: notify-rust over D-Bus, with a "default" action so clicking the pop-up opens the
//! record. Windows and macOS: the Tauri notification plugin; there, clicks on a pop-up are not
//! routed back to the app reliably, so the window's inbox has an "Open in ERPNext" button.

use tauri::AppHandle;

pub fn show(app: &AppHandle, title: &str, body: &str, url: Option<String>) {
    #[cfg(target_os = "linux")]
    {
        let app = app.clone();
        let (title, body) = (title.to_string(), body.to_string());
        // One short-lived thread per pop-up: it waits for a click or for the pop-up to close.
        std::thread::spawn(move || {
            let mut notification = notify_rust::Notification::new();
            notification
                .appname("Notification Alerts")
                .summary(&title)
                .body(&body)
                .icon("notification-alerts");
            if url.is_some() {
                notification.action("default", "Open in ERPNext");
            }
            match notification.show() {
                Ok(handle) => {
                    if let Some(url) = url {
                        handle.wait_for_action(|action| {
                            if action == "default" {
                                if let Err(error) = crate::open_record(&app, &url) {
                                    eprintln!("could not open record: {error}");
                                }
                            }
                        });
                    }
                }
                Err(error) => eprintln!("could not show notification: {error}"),
            }
        });
    }

    #[cfg(not(target_os = "linux"))]
    {
        use tauri_plugin_notification::NotificationExt;
        let _ = url;
        if let Err(error) = app.notification().builder().title(title).body(body).show() {
            eprintln!("could not show notification: {error}");
        }
    }
}
