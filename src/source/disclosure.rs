//! Conservative input screening. Byte matches are ASCII case insensitive.
//! They supplement explicit grants and do not guarantee confidentiality.
use crate::problem::{Problem, Result};
use memchr::memmem::Finder;
use std::sync::LazyLock;

const MARKERS: &[&str] = &[
    "-----begin private",
    "-----begin openssh",
    "-----begin rsa",
    "-----begin ec private",
    "authorization:",
    "bearer ",
    "ghp_",
    "github_pat_",
    "sk-proj-",
    "sk-ant-",
    "xoxb-",
    "password=",
    "password: ",
    "client_secret",
    "access_token",
    "refresh_token",
    "api_key=",
    "api_key =",
    "api-key:",
    "aws_secret_access_key",
    "aws_bearer_token_bedrock=",
    "session_token",
    "set-cookie:",
];

const FOLD_BYTES: usize = 8192;
const OVERLAP: usize = {
    let mut i = 0;
    let mut longest = 0;
    while i < MARKERS.len() {
        let n = MARKERS[i].len();
        if n > longest {
            longest = n;
        }
        i += 1;
    }
    assert!(longest > 0 && longest <= FOLD_BYTES);
    longest - 1
};

fn marker(input: &[u8]) -> bool {
    // Fold into a fixed buffer, including all possible cross-page matches.
    // An ASCII marker cannot start in a UTF-8 continuation sequence.
    static MATCHERS: LazyLock<Vec<Finder<'static>>> =
        LazyLock::new(|| MARKERS.iter().map(|s| Finder::new(s.as_bytes())).collect());
    let mut scratch = [0u8; FOLD_BYTES];
    let mut rest = input;
    loop {
        let n = rest.len().min(FOLD_BYTES);
        let block = &mut scratch[..n];
        for (out, original) in block.iter_mut().zip(rest) {
            *out = original.to_ascii_lowercase();
        }
        if MATCHERS.iter().any(|f| f.find(block).is_some()) {
            return true;
        }
        if n == rest.len() {
            return false;
        }
        rest = &rest[n - OVERLAP..];
    }
}

fn token(word: &[u8]) -> bool {
    (word.len() >= 20
        && (word[..3].eq_ignore_ascii_case(b"sk-")
            || word[..4].eq_ignore_ascii_case(b"akia")
            || word[..4].eq_ignore_ascii_case(b"absk")))
        || (word.len() >= 44
            && word.iter().filter(|b| b.is_ascii_digit()).count() > 5
            && word.iter().filter(|b| b.is_ascii_alphabetic()).count() > 7
            && !word.iter().all(|b| b.is_ascii_hexdigit()))
}

/// Only the *classification* of an unfinished word crosses a page
/// boundary. Even a single, multi-gigabyte identifier uses constant space.
#[derive(Default)]
pub(super) struct Screen {
    prefix: [u8; 4],
    length: usize,
    digits: usize,
    letters: usize,
    non_hex: bool,
}

impl Screen {
    fn append(&mut self, s: &[u8]) -> Result<()> {
        let filled = self.length.min(4);
        let take = (4 - filled).min(s.len());
        self.prefix[filled..filled + take].copy_from_slice(&s[..take]);
        self.length += s.len();
        self.digits += s.iter().filter(|b| b.is_ascii_digit()).count();
        self.letters += s.iter().filter(|b| b.is_ascii_alphabetic()).count();
        self.non_hex |= s.iter().any(|b| !b.is_ascii_hexdigit());
        if self.length >= 20
            && (self.prefix[..3].eq_ignore_ascii_case(b"sk-")
                || self.prefix.eq_ignore_ascii_case(b"akia")
                || self.prefix.eq_ignore_ascii_case(b"absk"))
            || self.length >= 44 && self.digits > 5 && self.letters > 7 && self.non_hex
        {
            return Err(credential_error());
        }
        Ok(())
    }
    /// The caller keeps at least OVERLAP bytes of lookahead except at EOF.
    /// Count words once, but scan ASCII markers across the lookahead too.
    pub(super) fn page(&mut self, window: &str, consume: usize) -> Result<()> {
        debug_assert!(consume == window.len() || window.len() - consume >= OVERLAP);
        let s = &window[..consume];
        let mut start = 0;
        let mut unicode = false;
        let bytes = s.as_bytes();
        for (i, &b) in bytes.iter().enumerate() {
            if b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'/' | b'+') {
                continue;
            }
            if b.is_ascii_control() && !matches!(b, b'\n' | b'\r' | b'\t') {
                return Err(display_error());
            }
            unicode |= !b.is_ascii();
            if start == 0 && self.length != 0 {
                self.append(&bytes[..i])?;
                *self = Self::default();
            } else if i - start >= 20 && token(&bytes[start..i]) {
                return Err(credential_error());
            }
            start = i + 1;
        }
        self.append(&bytes[start..])?;
        if unicode && unsafe_unicode(s) {
            return Err(display_error());
        }
        if marker(window.as_bytes()) {
            return Err(credential_error());
        }
        Ok(())
    }
}

fn unsafe_unicode(s: &str) -> bool {
    s.chars().any(|c| c.is_control() && !matches!(c,'\n'|'\r'|'\t')
        || matches!(c,'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}'))
}
fn display_error() -> Problem {
    Problem::blocked(
        "Withheld binary content, a control character or an invisible display override.",
    )
}
fn credential_error() -> Problem {
    Problem::blocked(
        "Withheld potential credentials. Narrow the approved input or remove sensitive data.",
    )
}

pub fn safe_text(s: &str) -> Result<()> {
    let bytes = s.as_bytes();
    let mut start = 0;
    let mut unicode = false;
    let mut credential = false;
    // Check complete tokens against the original bytes, regardless of the
    // number of pages they cross. Every non-ASCII character separates words.
    for (i, &b) in bytes.iter().enumerate() {
        if b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'/' | b'+') {
            continue;
        }
        if b.is_ascii_control() && !matches!(b, b'\n' | b'\r' | b'\t') {
            return Err(display_error());
        }
        unicode |= !b.is_ascii();
        if i - start >= 20 && token(&bytes[start..i]) {
            credential = true;
        }
        start = i + 1;
    }
    if unicode && unsafe_unicode(s) {
        return Err(display_error());
    }
    if credential || token(&bytes[start..]) || marker(bytes) {
        return Err(credential_error());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn original_allowed(text: &str) -> bool {
        if text.chars().any(|c| c.is_control() && !matches!(c,'\n'|'\r'|'\t')
            || matches!(c,'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}')) {
            return false;
        }
        let lower = text.to_ascii_lowercase();
        !MARKERS.iter().any(|needle| lower.contains(needle))
            && !lower
                .split(|c: char| !c.is_ascii_alphanumeric() && !"_-/+".contains(c))
                .any(|s| {
                    (s.starts_with("sk-") && s.len() >= 20)
                        || ((s.starts_with("akia") || s.starts_with("absk")) && s.len() >= 20)
                        || (s.len() >= 44
                            && s.bytes().filter(|b| b.is_ascii_digit()).count() > 5
                            && s.bytes().filter(|b| b.is_ascii_lowercase()).count() > 7
                            && !s.bytes().all(|b| b.is_ascii_hexdigit()))
                })
    }

    #[test]
    fn marker_scans_cover_every_possible_split_and_case() {
        assert_eq!(MARKERS.len(), 23);
        for &pattern in MARKERS {
            for at in 0..=pattern.len() {
                let input = format!(
                    "{}{}{}!",
                    ".".repeat(FOLD_BYTES - at),
                    pattern[..at].to_uppercase(),
                    &pattern[at..]
                );
                assert!(safe_text(&input).is_err(), "{pattern} at {at}");
            }
        }
        let mut full = ".".repeat(super::super::FILE_CAP - 10);
        full.push_str("SeT-COokIE");
        assert!(safe_text(&full).is_ok());
        full.replace_range(0..1, "");
        full.push(':');
        assert!(safe_text(&full).is_err());
    }

    #[test]
    fn controls_and_token_classification_agree_with_legacy_input_checks() {
        let alphabet: Vec<_> = (0u8..=127)
            .map(char::from)
            .chain([
                'é', '🧩', '文', '\u{80}', '\u{9f}', '\u{061c}', '\u{200d}', '\u{202e}',
                '\u{206f}', '\u{feff}',
            ])
            .collect();
        for c in alphabet {
            for prefix in ["", "AkIA", "ABSK", "sK-", "exactly123456/abcdefgh+", "aB9f"] {
                for n in [15, 16, 17, 20, 21, 40, 44, 45] {
                    let input = format!(
                        "{prefix}{}{}{}",
                        "B".repeat(n / 2),
                        c,
                        "B".repeat(n - n / 2)
                    );
                    assert_eq!(
                        safe_text(&input).is_ok(),
                        original_allowed(&input),
                        "{input:?}"
                    );
                }
            }
        }
        for n in [
            FOLD_BYTES - 7,
            FOLD_BYTES * 2 - 13,
            super::super::FILE_CAP - 100,
        ] {
            for word in [
                "sk-".to_owned() + &"q".repeat(17),
                "AKIA".to_owned() + &"a".repeat(16),
                "f".repeat(48) + "123456",
                "N".repeat(48) + "123456",
                "天\r\né".repeat(6),
            ] {
                let input = format!("{}{word}", " ".repeat(n));
                assert_eq!(safe_text(&input).is_ok(), original_allowed(&input));
            }
        }
    }
}
