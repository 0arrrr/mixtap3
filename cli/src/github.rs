//! Small helpers to install from a project's latest GitHub release: fetch the
//! release JSON, pick an asset, download it and verify its SHA-256 digest.
//! Shared by Engram (`ai.rs`) and Gentle Shell (`gentle.rs`).

use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use crate::install::{strs, Ctx};

/// One downloadable file of a release.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Asset {
    pub(crate) name: String,
    pub(crate) url: String,
    /// Lowercase hex SHA-256 from the API's `digest` field, when present.
    pub(crate) sha256: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Release {
    pub(crate) tag: String,
    pub(crate) assets: Vec<Asset>,
}

impl Release {
    /// The first asset whose name satisfies `predicate`.
    pub(crate) fn find_asset(&self, predicate: impl Fn(&str) -> bool) -> Option<&Asset> {
        self.assets.iter().find(|asset| predicate(&asset.name))
    }
}

/// Parse the `releases/latest` API response. Assets without a name or a
/// download URL are ignored.
pub(crate) fn parse_release(value: &Value) -> Option<Release> {
    let assets = value
        .get("assets")?
        .as_array()?
        .iter()
        .filter_map(|asset| {
            Some(Asset {
                name: asset.get("name")?.as_str()?.to_string(),
                url: asset.get("browser_download_url")?.as_str()?.to_string(),
                sha256: asset
                    .get("digest")
                    .and_then(Value::as_str)
                    .and_then(parse_digest),
            })
        })
        .collect();
    let tag = value
        .get("tag_name")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_string();
    Some(Release { tag, assets })
}

/// `"sha256:<hex>"` -> the lowercase hex, or `None` for any other algorithm
/// or a malformed value.
pub(crate) fn parse_digest(digest: &str) -> Option<String> {
    let hex = digest.strip_prefix("sha256:")?;
    (hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit()))
        .then(|| hex.to_ascii_lowercase())
}

/// Fetch and parse `url` (a `releases/latest` API endpoint).
pub(crate) fn fetch_latest(url: &str) -> Option<Release> {
    let output = Command::new("curl")
        .args(["-fsSL", "--retry", "3", "--connect-timeout", "15", url])
        .stdin(Stdio::null())
        .output()
        .ok()
        .filter(|output| output.status.success())?;
    let value: Value = serde_json::from_slice(&output.stdout).ok()?;
    parse_release(&value)
}

/// Download `url` to `target` with curl.
pub(crate) fn download(ctx: &Ctx, url: &str, target: &Path) -> bool {
    let target = target.to_string_lossy().to_string();
    ctx.run(
        "curl",
        &strs([
            "-fsSL",
            "--retry",
            "3",
            "--connect-timeout",
            "15",
            "-o",
            target.as_str(),
            url,
        ]),
    )
}

/// SHA-256 of a file, via `sha256sum`.
pub(crate) fn sha256_of(path: &Path) -> Option<String> {
    let output = Command::new("sha256sum")
        .arg(path)
        .stdin(Stdio::null())
        .output()
        .ok()
        .filter(|output| output.status.success())?;
    let text = String::from_utf8(output.stdout).ok()?;
    text.split_whitespace().next().map(str::to_ascii_lowercase)
}

/// Whether the file at `path` hashes to `expected` (lowercase hex).
pub(crate) fn verify_sha256(path: &Path, expected: &str) -> bool {
    sha256_of(path).is_some_and(|actual| actual.eq_ignore_ascii_case(expected))
}

/// Depth-first search for a file called `name`.
pub(crate) fn find_file(dir: &Path, name: &str) -> Option<PathBuf> {
    for entry in fs::read_dir(dir).ok()?.flatten() {
        let path = entry.path();
        if path.is_dir() {
            if let Some(found) = find_file(&path, name) {
                return Some(found);
            }
        } else if path.file_name().is_some_and(|file| file == name) {
            return Some(path);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_assets_digests_and_tag() {
        let hex = "ab".repeat(32);
        let release = parse_release(&json!({
            "tag_name": "v1.2.3",
            "assets": [
                {"name": "a.tar.gz", "browser_download_url": "https://x/a", "digest": format!("sha256:{hex}")},
                {"name": "b.tar.gz", "browser_download_url": "https://x/b"},
                {"name": "no-url"}
            ]
        }))
        .expect("release");
        assert_eq!(release.tag, "v1.2.3");
        assert_eq!(release.assets.len(), 2);
        assert_eq!(release.assets[0].sha256.as_deref(), Some(hex.as_str()));
        assert_eq!(release.assets[1].sha256, None);
        assert_eq!(
            release
                .find_asset(|n| n.starts_with('b'))
                .map(|a| a.url.as_str()),
            Some("https://x/b")
        );
    }

    #[test]
    fn rejects_bad_digests() {
        assert_eq!(parse_digest("sha1:abcd"), None);
        assert_eq!(parse_digest("sha256:abcd"), None);
        assert_eq!(parse_digest(&format!("sha256:{}", "g".repeat(64))), None);
        let upper = format!("sha256:{}", "AB".repeat(32));
        assert_eq!(parse_digest(&upper), Some("ab".repeat(32)));
    }

    #[test]
    fn verifies_a_file_digest() {
        let dir = tempfile::tempdir().expect("tempdir");
        let file = dir.path().join("f");
        fs::write(&file, "hello\n").expect("write");
        let expected = "5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03";
        assert!(verify_sha256(&file, expected));
        assert!(!verify_sha256(&file, &"0".repeat(64)));
    }
}
