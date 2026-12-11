//! Site address rules and the only URLs the app will ever open.

use std::net::IpAddr;
use url::Url;

/// Turn what a person typed (or a pairing link carried) into a bare origin.
/// https is required, except for development hosts on this machine or the local network.
pub fn normalise(input: &str) -> Result<String, String> {
    let mut text = input.trim().trim_end_matches('/').to_string();
    if text.is_empty() {
        return Err("Enter your ERPNext site address.".into());
    }
    if !text.contains("://") {
        text = format!("https://{text}");
    }
    let url = Url::parse(&text).map_err(|_| "That doesn't look like a site address.".to_string())?;
    let host = url
        .host_str()
        .ok_or_else(|| "That doesn't look like a site address.".to_string())?
        .to_ascii_lowercase();
    if !url.username().is_empty() || url.password().is_some() {
        return Err("Remove the user name from the site address.".into());
    }
    match url.scheme() {
        "https" => {}
        "http" if is_local(&host) => {}
        "http" => return Err("Use the https:// address of your ERPNext site.".into()),
        _ => return Err("That doesn't look like a site address.".into()),
    }
    Ok(url.origin().ascii_serialization())
}

fn is_local(host: &str) -> bool {
    if host == "localhost" || host.ends_with(".localhost") || host.ends_with(".local") {
        return true;
    }
    match host.trim_start_matches('[').trim_end_matches(']').parse::<IpAddr>() {
        Ok(IpAddr::V4(ip)) => ip.is_loopback() || ip.is_private() || ip.is_link_local(),
        Ok(IpAddr::V6(ip)) => ip.is_loopback(),
        Err(_) => false,
    }
}

/// A record link from the server, resolved against the connected site.
/// Anything that would leave the site, or is not a Desk route, is refused.
pub fn record_url(site: &str, path: &str) -> Option<String> {
    let base = Url::parse(site).ok()?;
    let path = if path.is_empty() { "/app" } else { path };
    if !(path == "/app" || path.starts_with("/app/")) {
        return None;
    }
    let joined = base.join(path).ok()?;
    (joined.origin() == base.origin()).then(|| joined.to_string())
}

/// `erpnext-alerts://pair?site=...&code=...` -> (site, code)
pub fn parse_pair_link(link: &Url) -> Option<(String, String)> {
    if link.scheme() != "erpnext-alerts" {
        return None;
    }
    let target = link.host_str().unwrap_or_default().to_string() + link.path();
    if target.trim_matches('/') != "pair" {
        return None;
    }
    let mut site = None;
    let mut code = None;
    for (key, value) in link.query_pairs() {
        match key.as_ref() {
            "site" => site = Some(value.to_string()),
            "code" => code = Some(value.to_string()),
            _ => {}
        }
    }
    let code = normalise_code(&code?)?;
    Some((normalise(&site?).ok()?, code))
}

pub fn normalise_code(code: &str) -> Option<String> {
    const ALPHABET: &str = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    let code: String = code
        .to_ascii_uppercase()
        .chars()
        .filter(|c| ALPHABET.contains(*c))
        .collect();
    (code.len() == 8).then_some(code)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn site_rules() {
        assert_eq!(normalise("erp.example.com/app/home").unwrap(), "https://erp.example.com");
        assert_eq!(normalise("http://evamp.local:8000").unwrap(), "http://evamp.local:8000");
        assert_eq!(normalise("http://192.168.1.5").unwrap(), "http://192.168.1.5");
        assert!(normalise("http://erp.example.com").is_err());
        assert!(normalise("https://user:pw@erp.example.com").is_err());
        assert!(normalise("javascript:alert(1)").is_err());
    }

    #[test]
    fn only_desk_urls_on_the_connected_site_open() {
        let site = "https://erp.example.com";
        assert_eq!(
            record_url(site, "/app/purchase-order/PO%201").as_deref(),
            Some("https://erp.example.com/app/purchase-order/PO%201")
        );
        assert_eq!(record_url(site, "").as_deref(), Some("https://erp.example.com/app"));
        assert!(record_url(site, "//evil.example/app").is_none());
        assert!(record_url(site, "https://evil.example/app").is_none());
        assert!(record_url(site, "/files/x.pdf").is_none());
        assert!(record_url(site, "/application").is_none());
    }

    #[test]
    fn pair_links() {
        let link = Url::parse("erpnext-alerts://pair?site=https%3A%2F%2Ferp.example.com&code=ab2c-d3fg").unwrap();
        assert_eq!(
            parse_pair_link(&link),
            Some(("https://erp.example.com".into(), "AB2CD3FG".into()))
        );
        let insecure = Url::parse("erpnext-alerts://pair?site=http%3A%2F%2Fevil.example&code=AB2CD3FG").unwrap();
        assert!(parse_pair_link(&insecure).is_none());
        let other = Url::parse("erpnext-alerts://unpair?site=https%3A%2F%2Ferp.example.com&code=AB2CD3FG").unwrap();
        assert!(parse_pair_link(&other).is_none());
    }
}
