//! The device token, kept only in the OS credential store.
//! keyring calls block (D-Bus on Linux), so they run on the blocking pool.

use crate::store::Connection;

const SERVICE: &str = "io.github.parthf.notification-alerts";

fn entry(connection: &Connection) -> keyring::Result<keyring::Entry> {
    keyring::Entry::new(SERVICE, &format!("{}#{}", connection.site, connection.device))
}

pub async fn save(connection: &Connection, token: &str) -> Result<(), String> {
    let (connection, token) = (connection.clone(), token.to_string());
    tauri::async_runtime::spawn_blocking(move || entry(&connection)?.set_password(&token))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| format!("Could not save the connection key in the system keyring: {e}"))
}

pub async fn load(connection: &Connection) -> Option<String> {
    let connection = connection.clone();
    tauri::async_runtime::spawn_blocking(move || entry(&connection)?.get_password())
        .await
        .ok()?
        .ok()
}

pub async fn delete(connection: &Connection) {
    let connection = connection.clone();
    let _ = tauri::async_runtime::spawn_blocking(move || entry(&connection)?.delete_credential()).await;
}
