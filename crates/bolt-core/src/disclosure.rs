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

// One bit per marker. Only a missing required byte may rule a literal
// out. The chosen byte set affects work, never the final verdict.
const _: () = assert!(!MARKERS.is_empty() && MARKERS.len() <= u32::BITS as usize);
const MARKER_MASK: u32 = u32::MAX >> (32 - MARKERS.len());
const KEYS: &[u8] = b"-_: =kxzwp";
const REQUIRED: [u32; KEYS.len()] = {
    let mut masks = [0; KEYS.len()];
    let mut i = 0;
    while i < MARKERS.len() {
        let word = MARKERS[i].as_bytes();
        let mut j = 0;
        while j < word.len() {
            assert!(word[j].is_ascii() && !word[j].is_ascii_uppercase());
            let mut k = 0;
            while k < KEYS.len() {
                if KEYS[k] == word[j] {
                    masks[k] |= 1 << i;
                }
                k += 1;
            }
            j += 1;
        }
        i += 1;
    }
    masks
};

fn candidates(block: &[u8]) -> u32 {
    let mut possible = MARKER_MASK;
    for (&key, &rules) in KEYS.iter().zip(&REQUIRED) {
        if possible & rules != 0 && memchr::memchr(key, block).is_none() {
            possible &= !rules;
        }
    }
    possible
}

// Common fragments cheaply rule out several literals even in code that
// contains every selected byte. Membership comes from the actual rules.
// Omit a search when it cannot save at least two exact matcher calls.
const FRAGMENTS: [&str; 7] = [
    "-----begin",
    "_token",
    "api",
    "password",
    "sk-",
    "_secret",
    "bearer",
];
struct Group {
    members: u32,
    finder: Finder<'static>,
}
static GROUPS: LazyLock<[Group; FRAGMENTS.len()]> = LazyLock::new(|| {
    FRAGMENTS.map(|fragment| {
        let mut members = 0;
        for (i, rule) in MARKERS.iter().enumerate() {
            if rule.contains(fragment) {
                members |= 1 << i;
            }
        }
        Group {
            members,
            finder: Finder::new(fragment.as_bytes()),
        }
    })
});

fn prune(block: &[u8], mut possible: u32) -> u32 {
    let multiple = |bits: u32| bits & bits.wrapping_sub(1) != 0;
    if multiple(possible) {
        for group in GROUPS.iter() {
            if multiple(group.members & possible) && group.finder.find(block).is_none() {
                possible &= !group.members;
            }
        }
    }
    possible
}

#[cfg(target_arch = "x86_64")]
mod markers_x86;

fn marker(input: &[u8]) -> bool {
    #[cfg(target_arch = "x86_64")]
    if input.len() >= 96 && std::arch::is_x86_feature_detected!("avx2") {
        // SAFETY: the CPU supports AVX2 and the input covers at least
        // one complete window, including its three bytes of lookahead.
        return unsafe { markers_x86::contains(input) };
    }
    portable_marker(input)
}

fn portable_marker(input: &[u8]) -> bool {
    // Always check a complete folded block, including enough overlap for
    // the longest literal. Apply the same mask to this exact block alone.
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
        let mut possible = prune(block, candidates(block));
        while possible != 0 {
            let index = possible.trailing_zeros() as usize;
            if MATCHERS[index].find(block).is_some() {
                return true;
            }
            possible &= possible - 1;
        }
        if n == rest.len() {
            return false;
        }
        rest = &rest[n - OVERLAP..];
    }
}

const MIN_WORD: usize = 20;
const _: () = assert!(MIN_WORD > 16);

#[cfg(target_arch = "x86_64")]
mod words_x86;

// An unfinished word can start before the unprocessed tail. Positions
// are byte offsets in this call's input. No pointer survives a call.
#[derive(Debug, PartialEq, Eq)]
struct Blocks {
    consumed: usize,
    start: usize,
    full_character_check: bool,
    credential: bool,
}

/// Each lane contributes at most one. Bounding the inner sum at 128
/// keeps byte arithmetic exact and lets portable builds use packed sums.
/// Only the block totals need a full-width counter.
#[inline]
fn count_ascii(bytes: &[u8], predicate: impl Fn(&u8) -> bool) -> usize {
    let mut count = 0;
    for chunk in bytes.chunks(128) {
        let subtotal: u8 = chunk.iter().map(|b| u8::from(predicate(b))).sum();
        count += usize::from(subtotal);
    }
    count
}

fn token(word: &[u8]) -> bool {
    (word.len() >= MIN_WORD
        && (word[..3].eq_ignore_ascii_case(b"sk-")
            || word[..4].eq_ignore_ascii_case(b"akia")
            || word[..4].eq_ignore_ascii_case(b"absk")))
        || (word.len() >= 44
            && count_ascii(word, u8::is_ascii_digit) > 5
            && count_ascii(word, u8::is_ascii_alphabetic) > 7
            && !word.iter().all(|b| b.is_ascii_hexdigit()))
}

/// Only the *classification* of an unfinished word crosses a page
/// boundary. Even a single, multi-gigabyte identifier uses constant space.
#[derive(Default)]
pub struct Screen {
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
        self.digits += count_ascii(s, u8::is_ascii_digit);
        self.letters += count_ascii(s, u8::is_ascii_alphabetic);
        self.non_hex |= s.iter().any(|b| !b.is_ascii_hexdigit());
        if self.length >= MIN_WORD
            && (self.prefix[..3].eq_ignore_ascii_case(b"sk-")
                || self.prefix.eq_ignore_ascii_case(b"akia")
                || self.prefix.eq_ignore_ascii_case(b"absk"))
            || self.length >= 44 && self.digits > 5 && self.letters > 7 && self.non_hex
        {
            return Err(credential_error());
        }
        Ok(())
    }
    #[inline]
    fn complete<const FINAL: bool>(
        &mut self,
        bytes: &[u8],
        start: usize,
        end: usize,
    ) -> Result<bool> {
        if !FINAL && start == 0 && self.length != 0 {
            self.append(&bytes[..end])?;
            *self = Self::default();
            Ok(false)
        } else {
            Ok(end - start >= MIN_WORD && token(&bytes[start..end]))
        }
    }

    /// Classify each 16-byte block by its first and last separators.
    /// Every word strictly between those two is shorter than the minimum
    /// 20-byte credential. Any longer word has to cross a block boundary.
    /// A separator never belongs to the unfinished word on either side.
    fn portable<const FINAL: bool>(&mut self, bytes: &[u8]) -> Result<Blocks> {
        let mut start = 0;
        let mut credential = false;
        let mut full_character_check = false;
        let (blocks, tail) = bytes.as_chunks::<16>();
        for (index, block) in blocks.iter().enumerate() {
            let mut separators = [0u8; 16];
            let mut plain = [0u8; 16];
            for i in 0..16 {
                let b = block[i];
                // Independent lanes allow auto-vectorization with no
                // target-specific instructions or unaligned pointer loads.
                plain[i] =
                    u8::from((b.wrapping_sub(32) < 95) | (b == 13) | (b.wrapping_sub(9) < 2));
                let word = ((b | 32).wrapping_sub(b'a') < 26)
                    | (b.wrapping_sub(b'0') < 10)
                    | (b == b'-')
                    | (b == b'_')
                    | (b == b'/')
                    | (b == b'+');
                separators[i] = u8::from(!word);
            }
            if plain != [1; 16] {
                full_character_check = true; // validate the original UTF-8 string once
            }
            let mask = u128::from_le_bytes(separators);
            if mask == 0 {
                continue;
            }
            let end = index * 16 + mask.trailing_zeros() as usize / 8;
            credential |= self.complete::<FINAL>(bytes, start, end)?;
            start = (index + 1) * 16 - mask.leading_zeros() as usize / 8;
        }
        Ok(Blocks {
            consumed: bytes.len() - tail.len(),
            start,
            full_character_check,
            credential,
        })
    }

    #[inline]
    fn blocks<const FINAL: bool>(&mut self, bytes: &[u8]) -> Result<Blocks> {
        #[cfg(target_arch = "x86_64")]
        if bytes.len() >= 512 && std::arch::is_x86_feature_detected!("avx512bw") {
            // SAFETY: the AVX-512 byte/word extension was confirmed for this process.
            return unsafe { self.wide64::<FINAL>(bytes) };
        }
        #[cfg(target_arch = "x86_64")]
        if bytes.len() >= 96 && std::arch::is_x86_feature_detected!("avx2") {
            // SAFETY: AVX2 support was confirmed for this process.
            return unsafe { self.wide::<FINAL>(bytes) };
        }
        self.portable::<FINAL>(bytes)
    }

    fn words<const FINAL: bool>(&mut self, s: &str) -> Result<()> {
        let bytes = s.as_bytes();
        let Blocks {
            consumed,
            mut start,
            mut full_character_check,
            mut credential,
        } = self.blocks::<FINAL>(bytes)?;
        let tail = &bytes[consumed..];
        // The final short block uses the reference byte classification.
        for (offset, &b) in tail.iter().enumerate() {
            if b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'/' | b'+') {
                continue;
            }
            if b.is_ascii_control() && !matches!(b, b'\n' | b'\r' | b'\t') {
                return Err(display_error());
            }
            full_character_check |= !b.is_ascii();
            let end = consumed + offset;
            credential |= self.complete::<FINAL>(bytes, start, end)?;
            start = end + 1;
        }
        if full_character_check && unsafe_unicode(s) {
            return Err(display_error());
        }
        if credential || FINAL && token(&bytes[start..]) {
            return Err(credential_error());
        }
        if !FINAL {
            self.append(&bytes[start..])?;
        }
        Ok(())
    }

    /// The caller keeps at least OVERLAP bytes of lookahead except at EOF.
    /// Count words once, but scan ASCII markers across the lookahead too.
    pub fn page(&mut self, window: &str, consume: usize) -> Result<()> {
        debug_assert!(consume == window.len() || window.len() - consume >= OVERLAP);
        self.words::<false>(&window[..consume])?;
        if marker(window.as_bytes()) {
            return Err(credential_error());
        }
        Ok(())
    }
}

fn unsafe_unicode(s: &str) -> bool {
    // This input is already valid UTF-8. Check 16 possible *starts* at a
    // time, with two bytes of lookahead. No continuation can be a start.
    // Keep the second pass off ordinary ASCII pages (see Screen::words).
    let b = s.as_bytes();
    let end = b.len().saturating_sub(2) / 16 * 16;
    for pos in (0..end).step_by(16) {
        let first = &b[pos..pos + 16];
        let second = &b[pos + 1..pos + 17];
        let mut mask = [0u8; 16];
        for i in 0..16 {
            let x = first[i];
            let y = second[i];
            // C0 except tab, LF and CR, DEL, C1 and U+061C are decisive.
            // E2 80/81 and EF BB still need their third byte.
            let control = (x < 9)
                | (x.wrapping_sub(11) < 2)
                | (x.wrapping_sub(14) < 18)
                | (x == 127)
                | ((x == 0xc2) & (y < 0xa0))
                | ((x == 0xd8) & (y == 0x9c));
            let prefix = ((x == 0xe2) & ((y | 1) == 0x81)) | ((x == 0xef) & (y == 0xbb));
            mask[i] = u8::from(control | prefix);
        }
        if mask != [0; 16] {
            let third = &b[pos + 2..pos + 18];
            for i in 0..16 {
                let x = first[i];
                let y = second[i];
                let z = third[i];
                // U+200B..200F, U+202A..202E, U+2060..206F and U+FEFF.
                let restricted = ((y == 0x80)
                    & ((z.wrapping_sub(0x8b) < 5) | (z.wrapping_sub(0xaa) < 5)))
                    | ((y == 0x81) & (z.wrapping_sub(0xa0) < 16));
                mask[i] &= u8::from(
                    ((x != 0xe2) & (x != 0xef))
                        | ((x == 0xe2) & restricted)
                        | ((x == 0xef) & (z == 0xbf)),
                );
            }
            if mask != [0; 16] {
                return true;
            }
        }
    }
    // A scalar straddling the last block was checked at its leading byte.
    s[s.ceil_char_boundary(end)..].chars().any(|c| c.is_control() && !matches!(c,'\n'|'\r'|'\t')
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
    Screen::default().words::<true>(s)?;
    if marker(s.as_bytes()) {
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
    fn bounded_ascii_sums_match_scalar_counts_and_preserve_cross_page_thresholds() {
        for byte in 0..=255u8 {
            let data = [byte; 513];
            for n in [
                0, 1, 5, 6, 7, 8, 15, 16, 43, 44, 127, 128, 129, 255, 256, 511, 512, 513,
            ] {
                assert_eq!(
                    count_ascii(&data[..n], u8::is_ascii_digit),
                    n * usize::from(byte.is_ascii_digit())
                );
                assert_eq!(
                    count_ascii(&data[..n], u8::is_ascii_alphabetic),
                    n * usize::from(byte.is_ascii_alphabetic())
                );
            }
        }
        for n in [43, 44, 128, 129, 257, 613, 8193, 65537] {
            for (prefix, suffix) in [
                ("12345", "abcx"),
                ("12345", "abcx6"),
                ("123456", "bcdef"),
                ("123456", "abcg"),
            ] {
                let text = format!(
                    "{prefix}{}{suffix}",
                    "a".repeat(n - prefix.len() - suffix.len())
                );
                let expected = original_allowed(&text);
                assert_eq!(safe_text(&text).is_ok(), expected);
                for size in [7, 127, 128, 129, 4095, 65536] {
                    let mut screen = Screen::default();
                    let result = text.as_bytes().chunks(size).try_for_each(|part| {
                        screen.words::<false>(std::str::from_utf8(part).unwrap())
                    });
                    assert_eq!(result.is_ok(), expected, "length {n} split every {size}");
                }
            }
        }
    }

    #[test]
    fn missing_anchor_never_discards_a_possible_literal() {
        for (k, &anchor) in KEYS.iter().enumerate() {
            for (i, marker) in MARKERS.iter().enumerate() {
                assert_eq!(
                    REQUIRED[k] & (1 << i) != 0,
                    marker.as_bytes().contains(&anchor)
                );
            }
        }
        // Enumerate every presence set independently of the compiled masks.
        for mask in 0..1_usize << KEYS.len() {
            let bytes = KEYS
                .iter()
                .enumerate()
                .filter_map(|(i, &ch)| (mask & (1 << i) != 0).then_some(ch))
                .collect::<Vec<_>>();
            let possible = candidates(&bytes);
            for (i, rule) in MARKERS.iter().enumerate() {
                let expected = KEYS
                    .iter()
                    .all(|ch| bytes.contains(ch) || !rule.as_bytes().contains(ch));
                assert_eq!(possible & (1 << i) != 0, expected);
            }
        }
    }

    #[test]
    fn fragment_filter_handles_overlapping_groups_and_never_accepts_a_fragment_as_a_match() {
        for (fragment, group) in FRAGMENTS.iter().zip(GROUPS.iter()) {
            assert!(group.members.count_ones() >= 2);
            for (i, rule) in MARKERS.iter().enumerate() {
                assert_eq!(rule.contains(fragment), group.members & (1 << i) != 0);
            }
        }
        for mask in 0..1_usize << FRAGMENTS.len() {
            let mut text = KEYS.to_vec();
            for (i, part) in FRAGMENTS.iter().enumerate() {
                if mask & (1 << i) != 0 {
                    text.push(b'.');
                    text.extend_from_slice(part.as_bytes());
                }
            }
            assert!(!marker(&text));
            // Insert each full marker beside each set of unrelated fragments.
            let start = text.len();
            for (i, item) in MARKERS.iter().enumerate() {
                text.extend_from_slice(item.as_bytes());
                assert_ne!(prune(&text, candidates(&text)) & (1 << i), 0);
                assert!(marker(&text));
                text.truncate(start);
            }
        }
    }

    #[test]
    fn screening_matches_independent_case_fold_across_sparse_and_dense_inputs() {
        let mut state = 0x5136a3e8_u32;
        let mut random = || {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            state as usize
        };
        for i in 0..128 {
            let mut bytes = vec![b'.'; FOLD_BYTES * 2 + 33];
            for chunk in bytes.chunks_mut(257) {
                let set = if random() & 1 == 0 {
                    b"_Aa-Z0:=+@wXVjpKt  ".as_slice()
                } else {
                    b"--.U9.".as_slice()
                };
                for byte in chunk {
                    *byte = set[random() % set.len()];
                }
            }
            if i % 3 != 0 {
                let item = MARKERS[random() % MARKERS.len()].as_bytes();
                let at = random() % (bytes.len() - item.len() + 1);
                for (idx, &byte) in item.iter().enumerate() {
                    bytes[at + idx] = if random() & 1 == 1 {
                        byte.to_ascii_uppercase()
                    } else {
                        byte
                    };
                }
            }
            let lower = String::from_utf8(bytes.to_ascii_lowercase()).unwrap();
            let expected = MARKERS.iter().any(|needle| lower.contains(needle));
            assert_eq!(marker(&bytes), expected);
        }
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

    #[test]
    fn every_separator_mask_agrees_with_complete_scalar_words() {
        let mut data =
            *b"sk-aaaaaaaaaaaaa________________1234567890abcdefghijklmnopqrstuvwxyzABCDE";
        for pattern in 0..=u16::MAX {
            for (i, c) in data[16..32].iter_mut().enumerate() {
                *c = if pattern & (1 << i) == 0 { b'x' } else { b'.' };
            }
            let text = std::str::from_utf8(&data).unwrap();
            let expected = !data.split(|&b| b == b'.').any(token);
            assert_eq!(
                Screen::default().words::<true>(text).is_ok(),
                expected,
                "mask {pattern}"
            );
            let mut stream = Screen::default();
            let at = usize::from(pattern) % text.len();
            let result = stream
                .words::<false>(&text[..at])
                .and_then(|_| stream.words::<false>(&text[at..]));
            assert_eq!(result.is_ok(), expected, "mask {pattern} split {at}");
        }
    }

    #[test]
    fn every_unicode_scalar_matches_the_display_policy_in_a_full_block() {
        let mut bytes = [b'.'; 34];
        let mut count = 0;
        for scalar in 0..=0x10ffff {
            let Some(c) = char::from_u32(scalar) else {
                continue;
            };
            let pos = scalar as usize % 16;
            let len = c.encode_utf8(&mut bytes[pos..]).len();
            let text = std::str::from_utf8(&bytes).unwrap();
            let banned = c.is_control() && !matches!(c, '\t' | '\n' | '\r')
                || matches!(c,'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}');
            assert_eq!(unsafe_unicode(text), banned, "U+{scalar:04X}");
            bytes[pos..pos + len].fill(b'.');
            count += 1;
        }
        assert_eq!(count, 1_112_064);
    }

    #[test]
    fn unicode_prefixes_and_neighbors_agree_at_every_block_and_tail_offset() {
        let cases = [0x80..=0xbf, 0x610..=0x61f, 0x2000..=0x207f, 0xfec0..=0xfeff];
        for c in cases.into_iter().flatten().filter_map(char::from_u32) {
            for lane in 0..32 {
                for tail in ["", "Ω", "Arabic ت … 📦 £", "\u{2060}"] {
                    let text = format!("{}{c}{tail}", ".".repeat(lane));
                    assert_eq!(
                        safe_text(&text).is_ok(),
                        original_allowed(&text),
                        "{text:?}"
                    );
                }
            }
        }
    }

    #[test]
    fn several_long_words_and_cross_page_prefixes_match_the_scalar_policy() {
        for lane in 0..64 {
            let left = ".".repeat(512 + lane);
            for (prefix, n) in [
                ("sK-", 19),
                ("sK-", 20),
                ("Akia", 21),
                ("abSk", 65),
                ("abcJ123456", 43),
                ("abcJ123456", 44),
                ("abcdef123456", 132),
            ] {
                let word = format!("{prefix}{}", "a".repeat(n - prefix.len()));
                // Exercise multiple possible starts in a single block. Include
                // a page containing only part of this word, and a Unicode tail.
                let text = format!(
                    "{left}{word}.{}.{}.{}文",
                    "L".repeat(20),
                    "a".repeat(22),
                    ".".repeat(545)
                );
                let expected = original_allowed(&text);
                assert_eq!(safe_text(&text).is_ok(), expected, "lane {lane}, len {n}");
                for at in [0, 1, 3, 4, n / 2, n - 1, n] {
                    let mid = left.len() + at;
                    let mut screen = Screen::default();
                    let result = screen
                        .page(&text, mid)
                        .and_then(|_| screen.page(&text[mid..], text.len() - mid));
                    assert_eq!(result.is_ok(), expected, "lane {lane}, len {n}, split {at}");
                }
            }
        }
    }

    #[test]
    fn complete_internal_words_and_page_carry_match_the_reference() {
        for offset in 0..32 {
            for prefix in ["aKiA", "abSK", "Sk-", "abcdef123456", "abcdefg12345"] {
                for len in [19, 20, 21, 31, 32, 33, 43, 44, 45] {
                    let word = format!("{prefix}{}", "G".repeat(len - prefix.len()));
                    // Pad both sides of the split so both calls can use wide blocks.
                    let left = ".".repeat(128 + offset);
                    let text = format!("{left}{word}.{}", "文☕\t".repeat(18));
                    let expected = original_allowed(&text);
                    assert_eq!(
                        safe_text(&text).is_ok(),
                        expected,
                        "{prefix} {len} at {offset}"
                    );
                    for n in [0, 1, 3, 4, 15, len - 1, len] {
                        let mid = left.len() + n;
                        let mut screen = Screen::default();
                        let result = screen
                            .page(&text, mid)
                            .and_then(|_| screen.page(&text[mid..], text.len() - mid));
                        assert_eq!(
                            result.is_ok(),
                            expected,
                            "{prefix} {len} at {offset}, split {n}"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn all_ascii_controls_separators_and_non_ascii_are_checked_in_every_lane() {
        for lane in 0..16 {
            for c in (0..=127u8).map(char::from).chain([
                '界', '☕', '\u{0080}', '\u{061c}', '\u{202e}', '\u{200b}', '\u{feff}',
            ]) {
                let prefix = format!("{}.Sk-{}", " ".repeat(12), "x".repeat(lane));
                let text = format!("{prefix}{c}{}! End.", "y".repeat(16 - lane));
                let expected = original_allowed(&text);
                assert_eq!(safe_text(&text).is_ok(), expected, "lane {lane} {c:?}");
                let mut stream = Screen::default();
                let result = stream
                    .words::<false>(&text[..prefix.len()])
                    .and_then(|_| stream.words::<false>(&text[prefix.len()..]));
                assert_eq!(result.is_ok(), expected, "lane {lane} split at {c:?}");
            }
        }
    }
}
