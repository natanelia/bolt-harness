use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fmt;

pub type Result<T> = std::result::Result<T, Problem>;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Unresolved,
    Cancelled,
    Failed,
    Blocked,
    Exhausted,
    Provider,
    Partial,
    Stale,
    Verified,
    Answered,
}

impl Status {
    pub fn code(self) -> u8 {
        match self {
            Self::Unresolved => 6,
            Self::Cancelled => 130,
            Self::Failed => 1,
            Self::Blocked => 2,
            Self::Exhausted => 3,
            Self::Provider => 4,
            Self::Partial | Self::Stale => 5,
            Self::Verified | Self::Answered => 0,
        }
    }

    pub fn title(self) -> &'static str {
        match self {
            Self::Unresolved => "Recovery required",
            Self::Cancelled => "Cancelled",
            Self::Failed => "Required assertion failed",
            Self::Blocked => "Blocked",
            Self::Exhausted => "Budget exhausted",
            Self::Provider => "Provider unavailable",
            Self::Partial => "Incomplete evidence",
            Self::Stale => "Stale evidence",
            Self::Verified => "Verified for this contract",
            Self::Answered => "Answered",
        }
    }

    pub fn priority(self) -> u8 {
        match self {
            Self::Unresolved => 0,
            Self::Cancelled => 1,
            Self::Failed => 2,
            Self::Blocked => 3,
            Self::Exhausted => 4,
            Self::Provider => 5,
            Self::Partial | Self::Stale => 6,
            Self::Verified | Self::Answered => 7,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Problem {
    pub status: Status,
    pub reason: String,
}
impl fmt::Display for Problem {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.reason)
    }
}
impl std::error::Error for Problem {}
impl Problem {
    pub fn new(status: Status, reason: impl Into<String>) -> Self {
        Self {
            status,
            reason: reason.into(),
        }
    }
    pub fn blocked(reason: impl Into<String>) -> Self {
        Self::new(Status::Blocked, reason)
    }
    pub fn partial(reason: impl Into<String>) -> Self {
        Self::new(Status::Partial, reason)
    }
    pub fn exhausted(reason: impl Into<String>) -> Self {
        Self::new(Status::Exhausted, reason)
    }
    pub fn stale(reason: impl Into<String>) -> Self {
        Self::new(Status::Stale, reason)
    }
    pub fn recovery(reason: impl Into<String>) -> Self {
        Self::new(Status::Unresolved, reason)
    }
    // Do not echo untrusted OS messages, paths, or parser excerpts.
    pub fn io(action: &'static str, error: std::io::Error) -> Self {
        Self::blocked(format!("{action} ({:?})", error.kind()))
    }
}

pub fn digest(domain: &str, parts: &[&[u8]]) -> String {
    hex::encode(digest_bytes(domain, parts))
}

/// Preserve the length-framed identity without an intermediate heap string.
pub fn digest_bytes(domain: &str, parts: &[&[u8]]) -> [u8; 32] {
    let mut d = Sha256::new();
    for p in std::iter::once(domain.as_bytes()).chain(parts.iter().copied()) {
        d.update((p.len() as u64).to_le_bytes());
        d.update(p);
    }
    d.finalize().into()
}
pub fn hash_json<T: Serialize>(domain: &str, thing: &T) -> String {
    digest(
        domain,
        &[&serde_json::to_vec(thing).expect("typed value is serializable")],
    )
}
/// Count exact serialized bytes, including escaping, without retaining the body.
pub fn json_bytes(value: &impl Serialize, limit: usize) -> serde_json::Result<usize> {
    struct Space(usize);
    impl std::io::Write for Space {
        fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
            self.0 = self
                .0
                .checked_sub(bytes.len())
                .ok_or(std::io::ErrorKind::FileTooLarge)?;
            Ok(bytes.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
    let mut space = Space(limit);
    serde_json::to_writer(&mut space, value)?;
    Ok(limit - space.0)
}

/// Match hash_json for immutable, deterministically serialized values. The
/// canonical hash prefixes each part with its length, so count first and
/// hash the second pass through a fixed buffer instead of a project-sized Vec.
pub fn streamed_digest(domain: &str, value: &impl Serialize) -> Result<String> {
    use std::io::{BufWriter, Write};
    let failed = || Problem::recovery("Cannot serialize immutable evidence for its digest.");
    let len = json_bytes(value, usize::MAX).map_err(|_| failed())?;
    let mut hash = Sha256::new();
    hash.update((domain.len() as u64).to_le_bytes());
    hash.update(domain.as_bytes());
    hash.update((len as u64).to_le_bytes());
    {
        let mut writer = BufWriter::with_capacity(16 * 1024, &mut hash);
        serde_json::to_writer(&mut writer, value).map_err(|_| failed())?;
        writer.flush().map_err(|_| failed())?;
    }
    Ok(hex::encode(hash.finalize()))
}

pub fn valid_hex(id: &str, length: usize) -> bool {
    id.len() == length
        && id
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}
pub fn short(id: &str) -> &str {
    id.get(..12).unwrap_or(id)
}
