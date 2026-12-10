//! HTTP client for `frappe_notification_alerts.desktop.*`.
//!
//! The device token goes in `X-NFA-Device-Token`, never `Authorization`, and redirects
//! are not followed so the token can never be forwarded to another host.

use serde::de::DeserializeOwned;
use serde::Deserialize;
use std::time::Duration;

pub const TOKEN_HEADER: &str = "X-NFA-Device-Token";
const METHOD_PREFIX: &str = "/api/method/frappe_notification_alerts.desktop.";

#[derive(Debug)]
pub enum ApiError {
    /// 401/403: the token was revoked, the user disabled, or the pairing code is invalid.
    Unauthorized(String),
    /// The server answered with an error.
    Http(u16, String),
    /// No answer: offline, DNS, TLS, timeout.
    Network(String),
}

impl ApiError {
    pub fn message(&self) -> String {
        match self {
            ApiError::Unauthorized(m) | ApiError::Http(_, m) | ApiError::Network(m) => m.clone(),
        }
    }
}

#[derive(Deserialize)]
struct Envelope<T> {
    message: T,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Text {
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub body: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct InboxText {
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub body: String,
    #[serde(default)]
    pub doctype: String,
    #[serde(default)]
    pub name: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Alert {
    pub id: u64,
    #[serde(default)]
    pub created: String,
    #[serde(default)]
    pub popup: bool,
    pub notification: Text,
    pub inbox: InboxText,
    #[serde(default)]
    pub url: String,
}

#[derive(Debug, Deserialize)]
pub struct Poll {
    pub enabled: bool,
    #[serde(default)]
    pub alerts: Vec<Alert>,
    pub cursor: u64,
    #[serde(default)]
    pub more: bool,
    #[serde(default)]
    pub poll_seconds: u64,
}

#[derive(Debug, Deserialize)]
pub struct Recent {
    #[serde(default)]
    pub alerts: Vec<Alert>,
}

#[derive(Debug, Deserialize)]
pub struct Claim {
    pub token: String,
    pub device: String,
    pub user: String,
    #[serde(default)]
    pub full_name: String,
    pub cursor: u64,
    #[serde(default)]
    pub poll_seconds: u64,
}

pub struct Api {
    client: reqwest::Client,
}

impl Api {
    pub fn new() -> Self {
        let client = reqwest::Client::builder()
            .timeout(Duration::from_secs(20))
            .connect_timeout(Duration::from_secs(10))
            .redirect(reqwest::redirect::Policy::none())
            .user_agent(concat!("NotificationAlertsDesktop/", env!("CARGO_PKG_VERSION")))
            .build()
            .expect("HTTP client");
        Self { client }
    }

    async fn post<T: DeserializeOwned>(
        &self,
        site: &str,
        method: &str,
        token: Option<&str>,
        form: &[(&str, String)],
    ) -> Result<T, ApiError> {
        let mut request = self
            .client
            .post(format!("{site}{METHOD_PREFIX}{method}"))
            .header("Accept", "application/json")
            .form(form);
        if let Some(token) = token {
            request = request.header(TOKEN_HEADER, token);
        }
        let response = request.send().await.map_err(|e| ApiError::Network(network_message(&e)))?;
        let status = response.status();
        let body = response.text().await.map_err(|e| ApiError::Network(network_message(&e)))?;
        if status.is_success() {
            return serde_json::from_str::<Envelope<T>>(&body)
                .map(|envelope| envelope.message)
                .map_err(|_| ApiError::Http(status.as_u16(), "The site did not answer like an ERPNext site with Notification Alerts installed.".into()));
        }
        if status.is_redirection() {
            return Err(ApiError::Http(
                status.as_u16(),
                "The site redirected the request. Use its final https:// address.".into(),
            ));
        }
        let message = server_message(&body).unwrap_or_else(|| match status.as_u16() {
            404 => "Notification Alerts is not installed or is out of date on this site.".into(),
            429 => "Too many attempts. Wait a few minutes and try again.".into(),
            code => format!("The site answered with an error ({code})."),
        });
        match status.as_u16() {
            401 | 403 => Err(ApiError::Unauthorized(message)),
            code => Err(ApiError::Http(code, message)),
        }
    }

    pub async fn claim(&self, site: &str, code: &str, device_name: &str) -> Result<Claim, ApiError> {
        self.post(
            site,
            "claim",
            None,
            &[
                ("code", code.to_string()),
                ("device_name", device_name.to_string()),
                ("platform", platform_label()),
                ("app_version", env!("CARGO_PKG_VERSION").to_string()),
            ],
        )
        .await
    }

    pub async fn poll(&self, site: &str, token: &str, after: u64) -> Result<Poll, ApiError> {
        self.post(
            site,
            "poll",
            Some(token),
            &[("after", after.to_string()), ("app_version", env!("CARGO_PKG_VERSION").to_string())],
        )
        .await
    }

    pub async fn recent(&self, site: &str, token: &str) -> Result<Recent, ApiError> {
        self.post(site, "recent", Some(token), &[("limit", "20".to_string())]).await
    }

    pub async fn disconnect(&self, site: &str, token: &str) -> Result<serde_json::Value, ApiError> {
        self.post(site, "disconnect", Some(token), &[]).await
    }
}

pub fn platform_label() -> String {
    match std::env::consts::OS {
        "linux" => "Linux",
        "windows" => "Windows",
        "macos" => "macOS",
        other => other,
    }
    .to_string()
}

fn network_message(error: &reqwest::Error) -> String {
    if error.is_timeout() {
        "The site did not answer in time.".into()
    } else if error.is_connect() {
        "Could not reach the site. Check the network connection.".into()
    } else {
        "Could not reach the site.".into()
    }
}

/// Frappe puts user-facing errors in `_server_messages` (a JSON list of JSON strings).
fn server_message(body: &str) -> Option<String> {
    let value: serde_json::Value = serde_json::from_str(body).ok()?;
    if let Some(raw) = value.get("_server_messages").and_then(|v| v.as_str()) {
        if let Ok(list) = serde_json::from_str::<Vec<String>>(raw) {
            for item in list {
                if let Ok(message) = serde_json::from_str::<serde_json::Value>(&item) {
                    if let Some(text) = message.get("message").and_then(|m| m.as_str()) {
                        return Some(strip_tags(text));
                    }
                }
            }
        }
    }
    value
        .get("exception")
        .and_then(|v| v.as_str())
        .map(|e| strip_tags(e.split_once(": ").map(|(_, m)| m).unwrap_or(e)))
}

fn strip_tags(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut in_tag = false;
    for ch in text.chars() {
        match ch {
            '<' => in_tag = true,
            '>' => in_tag = false,
            _ if !in_tag => out.push(ch),
            _ => {}
        }
    }
    out.trim().chars().take(300).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_frappe_error_messages() {
        let body = r#"{"exc_type":"AuthenticationError","_server_messages":"[\"{\\\"message\\\": \\\"This code has <b>expired</b>.\\\"}\"]"}"#;
        assert_eq!(server_message(body).as_deref(), Some("This code has expired."));
        let body = r#"{"exception":"frappe.exceptions.AuthenticationError: Desktop device is not connected."}"#;
        assert_eq!(server_message(body).as_deref(), Some("Desktop device is not connected."));
    }
}
