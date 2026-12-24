//! One pass through an untrusted optional diagnostic stream. No raw text
//! reaches a receipt, model or terminal. Only byte ranges and classifications
//! are serializable. A complete, screened small stream can be inspected in
//! memory by the adapter for its existing startup-error classification.
use crate::source::Screen;
use memchr::memmem;
use serde::{Deserialize, Serialize};
use std::collections::VecDeque;

const HEAD: usize = 4 * 1024;
const TAIL: usize = 32 * 1024;
const WINDOW: usize = 16 * 1024;
const BEFORE: usize = 4 * 1024;
const BLOCK: usize = 8192;
const LOOK: usize = 64;
const LABELS: &[(&[u8], Kind)] = &[
    (b"AssertionError", Kind::Assertion),
    (b"failed to initialize", Kind::Startup),
    (b"unexpected argument", Kind::Startup),
    (b"not a git repository", Kind::Startup),
    (b"error: invalid value", Kind::Startup),
    (b"timed out", Kind::Timeout),
    (b"panicked at", Kind::Panic),
];

#[derive(Debug, Copy, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Kind {
    Assertion,
    Startup,
    Timeout,
    Panic,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Evidence {
    head_end: u64,
    tail_start: u64,
    focus: Option<[u64; 2]>,
    category: Option<Kind>,
    pub lost: Vec<[u64; 2]>,
    invalid_utf8_at: Option<u64>,
    withheld: bool,
}
impl Evidence {
    fn gaps(&self) -> Vec<[u64; 2]> {
        let mut lost = Vec::new();
        let mut pos = self.head_end;
        if let Some([a, b]) = self.focus {
            if pos < a.min(self.tail_start) {
                lost.push([pos, a.min(self.tail_start)]);
            }
            pos = pos.max(b);
        }
        if pos < self.tail_start {
            lost.push([pos, self.tail_start]);
        }
        lost
    }
    pub(super) fn valid(&self, n: u64) -> bool {
        self.head_end == n.min(HEAD as u64)
            && self.tail_start == n.saturating_sub(TAIL as u64)
            && self
                .invalid_utf8_at
                .is_none_or(|at| at < n && self.withheld)
            && self
                .focus
                .is_none_or(|[a, b]| a < b && b <= n && b - a <= WINDOW as u64)
            && self.category.is_some() == (!self.withheld && self.focus.is_some())
            && self.lost == self.gaps()
    }
}

/// Bytes after a page's last safe cut are reconsidered together with
/// the next page. This handles partial UTF-8 and markers spanning reads.
#[derive(Default)]
struct Scanner {
    page: Vec<u8>,
    offset: u64,
    screen: Screen,
    withheld: bool,
    invalid: Option<u64>,
}
impl Scanner {
    fn consume(&mut self, end: bool) {
        let text = match std::str::from_utf8(&self.page) {
            Ok(s) => s,
            Err(e) if e.error_len().is_none() && !end => {
                std::str::from_utf8(&self.page[..e.valid_up_to()]).expect("valid prefix")
            }
            Err(e) => {
                self.invalid = Some(self.offset + e.valid_up_to() as u64);
                self.withheld = true;
                self.page.clear();
                return;
            }
        };
        let mut used = if end {
            text.len()
        } else {
            text.len().saturating_sub(LOOK)
        };
        while !text.is_char_boundary(used) {
            used -= 1;
        }
        if !self.withheld && self.screen.page(text, used).is_err() {
            self.withheld = true;
        }
        self.offset += used as u64;
        self.page.drain(..used);
    }
    fn feed(&mut self, mut bytes: &[u8]) {
        while !bytes.is_empty() && self.invalid.is_none() {
            if self.page.capacity() == 0 {
                self.page.reserve_exact(BLOCK);
            }
            let n = bytes.len().min(BLOCK - self.page.len());
            self.page.extend_from_slice(&bytes[..n]);
            bytes = &bytes[n..];
            if self.page.len() == BLOCK {
                self.consume(false);
            }
        }
    }
}

#[derive(Default)]
pub struct Preview {
    head: Vec<u8>,
    tail: VecDeque<u8>,
    window: Vec<u8>,
    focus: Option<(u64, Kind)>,
    scanner: Scanner,
    count: u64,
}

impl Preview {
    /// Locate a complete diagnostic marker, including one divided between
    /// arbitrary reads. The carry never includes a line-sized allocation.
    fn marker(&self, bytes: &[u8]) -> Option<(u64, Kind)> {
        let n = self.tail.len().min(LOOK);
        let mut seam = [0; LOOK * 2];
        for (slot, b) in seam[..n].iter_mut().rev().zip(self.tail.iter().rev()) {
            *slot = *b;
        }
        let extra = bytes.len().min(LOOK);
        seam[n..n + extra].copy_from_slice(&bytes[..extra]);
        LABELS
            .iter()
            .filter_map(|&(pattern, kind)| {
                debug_assert!(pattern.len() <= LOOK);
                memmem::find(&seam[..n + extra], pattern)
                    .map(|i| self.count - n as u64 + i as u64)
                    .or_else(|| memmem::find(bytes, pattern).map(|i| self.count + i as u64))
                    .map(|i| (i, kind))
            })
            .min_by_key(|x| x.0)
    }
    pub fn push(&mut self, bytes: &[u8]) {
        self.scanner.feed(bytes);
        let mut skip = 0;
        if self.focus.is_none()
            && let Some((offset, kind)) = self.marker(bytes)
        {
            let start = offset.saturating_sub(BEFORE as u64);
            self.focus = Some((start, kind));
            self.window.reserve_exact(WINDOW);
            let take = self.count.saturating_sub(start) as usize;
            self.window
                .extend(self.tail.iter().skip(self.tail.len() - take).copied());
            skip = start.saturating_sub(self.count) as usize;
        }
        if self.focus.is_some() && self.window.len() < WINDOW {
            let fresh = &bytes[skip..];
            self.window
                .extend_from_slice(&fresh[..fresh.len().min(WINDOW - self.window.len())]);
        }
        if self.head.len() < HEAD {
            self.head
                .extend_from_slice(&bytes[..bytes.len().min(HEAD - self.head.len())]);
        }
        if self.tail.capacity() == 0 {
            self.tail.reserve_exact(TAIL);
        }
        let fresh = &bytes[bytes.len().saturating_sub(TAIL)..];
        let old = (self.tail.len() + fresh.len()).saturating_sub(TAIL);
        self.tail.drain(..old);
        self.tail.extend(fresh);
        self.count += bytes.len() as u64;
    }
    pub fn finish(mut self) -> (Evidence, Vec<u8>) {
        if self.scanner.invalid.is_none() {
            self.scanner.consume(true);
        }
        let mut result = Evidence {
            head_end: self.head.len() as u64,
            tail_start: self.count - self.tail.len() as u64,
            focus: self.focus.map(|(a, _)| [a, a + self.window.len() as u64]),
            category: self
                .focus
                .filter(|_| !self.scanner.withheld)
                .map(|(_, kind)| kind),
            lost: Vec::new(),
            invalid_utf8_at: self.scanner.invalid,
            withheld: self.scanner.withheld,
        };
        result.lost = result.gaps();
        debug_assert!(result.valid(self.count));
        // No incomplete message, sensitive data or assembled fragments can
        // be interpreted as a startup rejection.
        let data = if result.withheld || self.count > (HEAD + TAIL) as u64 {
            Vec::new()
        } else {
            let skip = (self.head.len() as u64 - result.tail_start) as usize;
            self.head.reserve_exact(self.tail.len() - skip);
            self.head.extend(self.tail.into_iter().skip(skip));
            self.head
        };
        (result, data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_seams_produce_the_same_private_windows_and_loss_ranges() {
        let mut input = vec![b'.'; 65536];
        input.extend_from_slice(b"AssertionError");
        input.extend_from_slice(&[b'#'; 65536]);
        for width in [1, 3, 31, 127, 4095, 8192, 16391, 65542, input.len()] {
            let mut p = Preview::default();
            for bytes in input.chunks(width) {
                p.push(bytes);
            }
            let start = 65536 - BEFORE;
            assert_eq!(p.window, input[start..start + WINDOW]);
            assert_eq!(p.head, input[..HEAD]);
            assert!(p.tail.iter().eq(input[input.len() - TAIL..].iter()));
            let cap = p.head.capacity()
                + p.tail.capacity()
                + p.window.capacity()
                + p.scanner.page.capacity();
            assert!(cap <= 64 * 1024, "capacity {cap}");
            let (info, text) = p.finish();
            assert!(text.is_empty() && !info.withheld);
            assert_eq!(info.category, Some(Kind::Assertion));
            assert_eq!(
                info.lost,
                vec![
                    [HEAD as u64, start as u64],
                    [(start + WINDOW) as u64, (input.len() - TAIL) as u64]
                ]
            );
            let mut bad = info.clone();
            bad.lost[0][1] += 1;
            assert!(!bad.valid(input.len() as u64));
        }
    }

    #[test]
    fn split_utf8_controls_and_credentials_are_withheld_even_in_discarded_data() {
        for marker in [
            "aCcEsS_tOkEn",
            "Bearer ",
            "sk-01234567890123456789",
            "\u{202e}",
            "\x1b[2J",
        ] {
            for cut in 0..=marker.len() {
                let mut p = Preview::default();
                p.push(&vec![b'.'; BLOCK * 8 - cut]);
                p.push(&marker.as_bytes()[..cut]);
                p.push(&marker.as_bytes()[cut..]);
                p.push(&[b'.'; BLOCK * 8]);
                p.push(b"AssertionError");
                let (v, text) = p.finish();
                assert!(
                    text.is_empty()
                        && v.withheld
                        && v.invalid_utf8_at.is_none()
                        && v.category.is_none(),
                    "{v:?} {cut}"
                );
                assert!(
                    !serde_json::to_string(&v)
                        .unwrap()
                        .contains("AssertionError")
                );
            }
        }
        for tail in [&[0xe1][..], &[0xff], &[0xe1, 0x80, b'X']] {
            let mut p = Preview::default();
            p.push(&[b'.'; BLOCK - 1]);
            for b in tail {
                p.push(&[*b]);
            }
            let (v, text) = p.finish();
            assert!(text.is_empty() && v.withheld);
            assert_eq!(v.invalid_utf8_at, Some(BLOCK as u64 - 1));
        }
    }

    #[test]
    fn small_diagnostics_remain_identical_across_arbitrary_utf8_splits() {
        for n in [0, 1, HEAD, BLOCK - 1, BLOCK, TAIL - 1, TAIL + HEAD - 6] {
            let mut data = vec![b'.'; n];
            data.extend_from_slice("⟶⌘".as_bytes());
            let mut p = Preview::default();
            for chunk in data.chunks(523) {
                p.push(chunk);
            }
            let (v, text) = p.finish();
            assert_eq!(text, data);
            assert!(!v.withheld && v.lost.is_empty() && v.invalid_utf8_at.is_none());
        }
    }
}
