//! What survives a restart: the connection (no secret), the feed cursor, IDs already
//! shown, and a small inbox. The token itself is only ever in the OS credential store.

use serde::{de::DeserializeOwned, Deserialize, Serialize};
use std::collections::VecDeque;
use std::fs;
use std::io;
use std::path::Path;

use crate::api::Alert;

pub const INBOX_LIMIT: usize = 50;
const DELIVERED_LIMIT: usize = 1000;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Connection {
    pub site: String,
    pub device: String,
    pub user: String,
    #[serde(default)]
    pub full_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InboxItem {
    pub id: u64,
    pub created: String,
    pub title: String,
    pub body: String,
    pub doctype: String,
    pub name: String,
    pub url: String,
}

impl From<&Alert> for InboxItem {
    fn from(alert: &Alert) -> Self {
        Self {
            id: alert.id,
            created: alert.created.clone(),
            title: alert.inbox.title.clone(),
            body: alert.inbox.body.clone(),
            doctype: alert.inbox.doctype.clone(),
            name: alert.inbox.name.clone(),
            url: alert.url.clone(),
        }
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct Feed {
    /// Highest alert id fetched. Sent back as `after`, which also confirms receipt.
    pub cursor: u64,
    /// Ids already handled, so a retry or restart never pops the same alert twice.
    pub delivered: VecDeque<u64>,
    pub inbox: VecDeque<InboxItem>,
}

impl Feed {
    pub fn fresh(cursor: u64) -> Self {
        Self { cursor, ..Default::default() }
    }

    /// Record a batch and return only the alerts not handled before.
    /// Callers persist *before* showing pop-ups: a crash then loses a pop-up rather than repeating one.
    pub fn accept(&mut self, alerts: Vec<Alert>, cursor: u64) -> Vec<Alert> {
        let mut new = Vec::new();
        for alert in alerts {
            if self.delivered.contains(&alert.id) {
                continue;
            }
            self.delivered.push_back(alert.id);
            self.inbox.push_front(InboxItem::from(&alert));
            new.push(alert);
        }
        while self.delivered.len() > DELIVERED_LIMIT {
            self.delivered.pop_front();
        }
        self.inbox.truncate(INBOX_LIMIT);
        self.cursor = self.cursor.max(cursor);
        new
    }

    /// Fill the inbox from the server after a reinstall. Never pops up.
    pub fn merge_recent(&mut self, alerts: &[Alert]) {
        for alert in alerts {
            if !self.inbox.iter().any(|item| item.id == alert.id) {
                self.inbox.push_back(InboxItem::from(alert));
            }
        }
        self.inbox.make_contiguous().sort_by_key(|item| std::cmp::Reverse(item.id));
        self.inbox.truncate(INBOX_LIMIT);
    }
}

pub fn read<T: DeserializeOwned>(path: &Path) -> Option<T> {
    fs::read(path).ok().and_then(|bytes| serde_json::from_slice(&bytes).ok())
}

/// Write-then-rename so a crash or power cut never leaves a half-written file.
pub fn write<T: Serialize>(path: &Path, value: &T) -> io::Result<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, serde_json::to_vec_pretty(value)?)?;
    fs::rename(tmp, path)
}

pub fn remove(path: &Path) {
    let _ = fs::remove_file(path);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::api::{InboxText, Text};

    fn alert(id: u64) -> Alert {
        Alert {
            id,
            created: String::new(),
            popup: true,
            notification: Text { title: "ERPNext".into(), body: "New".into() },
            inbox: InboxText { title: format!("PO {id}"), body: String::new(), doctype: String::new(), name: String::new() },
            url: "/app".into(),
        }
    }

    #[test]
    fn retries_and_restarts_do_not_repeat() {
        let mut feed = Feed::fresh(10);
        assert_eq!(feed.accept(vec![alert(11), alert(12)], 12).len(), 2);
        // Same batch again (e.g. the ack poll failed and the server resent it).
        assert!(feed.accept(vec![alert(11), alert(12)], 12).is_empty());
        let restored: Feed = serde_json::from_slice(&serde_json::to_vec(&feed).unwrap()).unwrap();
        let mut restored = restored;
        assert!(restored.accept(vec![alert(12)], 12).is_empty());
        assert_eq!(restored.cursor, 12);
        assert_eq!(restored.inbox.front().unwrap().id, 12);
    }
}
