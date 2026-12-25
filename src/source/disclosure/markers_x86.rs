//! Search for a necessary four-byte fragment before checking full literals.
//! ASCII case changes preserve the low four bits. Sharing table entries can
//! create extra candidates, so only exact matches may decide the result.

use super::{MARKERS, OVERLAP, portable_marker, words_x86::vector};
use std::arch::x86_64::*;

// Group numbers fit in a byte mask. The choice of fragment affects work
// only. A const check below requires coverage of every configured literal.
const PIECES: &[(&[u8; 4], usize)] = &[
    (b"---b", 0),
    (b"xoxb", 0),
    (b"i-ke", 1),
    (b"i_ke", 1),
    (b"b_pa", 2),
    (b"riza", 2),
    (b"ghp_", 3),
    (b"-coo", 4),
    (b"sswo", 4),
    (b"sk-p", 5),
    (b"sk-a", 5),
    (b"eare", 6),
    (b"ecre", 6),
    (b"_tok", 7),
];

struct Filter {
    // One table per position, duplicated for the two shuffle lanes.
    masks: [[u8; 32]; 4],
    members: [u32; 8],
    offsets: [usize; MARKERS.len()],
}

const fn locate(word: &[u8]) -> (usize, usize) {
    let mut i = 0;
    while i < PIECES.len() {
        let (piece, group) = PIECES[i];
        let mut start = 0;
        while start + piece.len() <= word.len() {
            let mut n = 0;
            while n < piece.len() && piece[n] == word[start + n] {
                n += 1;
            }
            if n == piece.len() {
                return (start, group);
            }
            start += 1;
        }
        i += 1;
    }
    panic!("Choose a required ASCII fragment for every marker")
}

const FILTER: Filter = {
    let mut filter = Filter {
        masks: [[0; 32]; 4],
        members: [0; 8],
        offsets: [0; MARKERS.len()],
    };
    let mut i = 0;
    while i < MARKERS.len() {
        let word = MARKERS[i].as_bytes();
        let (start, group) = locate(word);
        filter.members[group] |= 1 << i;
        filter.offsets[i] = start;
        let mut pos = 0;
        while pos < 4 {
            let key = (word[start + pos] & 15) as usize;
            filter.masks[pos][key] |= 1 << group;
            filter.masks[pos][key + 16] = filter.masks[pos][key];
            pos += 1;
        }
        i += 1;
    }
    filter
};

fn confirmed(input: &[u8], position: usize, mut groups: u8) -> bool {
    while groups != 0 {
        let mut rules = FILTER.members[groups.trailing_zeros() as usize];
        while rules != 0 {
            let index = rules.trailing_zeros() as usize;
            let rule = MARKERS[index].as_bytes();
            if let Some(start) = position.checked_sub(FILTER.offsets[index])
                && let Some(value) = input.get(start..start + rule.len())
                && value.eq_ignore_ascii_case(rule)
            {
                return true;
            }
            rules &= rules - 1;
        }
        groups &= groups - 1;
    }
    false
}

#[target_feature(enable = "avx2")]
pub(super) fn contains(input: &[u8]) -> bool {
    let [a, b, c, d] = FILTER.masks.map(vector);
    // Check 32 possible fragment starts plus three bytes of lookahead.
    // Overlap the final window to include the last possible start.
    let last = input.len() - 35;
    let mut start = 0;
    let mut misses = 0;
    loop {
        let block: &[u8; 35] = input[start..].first_chunk().unwrap();
        // Shuffle zeros lanes with their high bit set. No ASCII marker
        // can require a byte outside ASCII.
        let p = _mm256_shuffle_epi8(a, vector(*block.first_chunk().unwrap()));
        let q = _mm256_shuffle_epi8(b, vector(*block[1..].first_chunk().unwrap()));
        let r = _mm256_shuffle_epi8(c, vector(*block[2..].first_chunk().unwrap()));
        let s = _mm256_shuffle_epi8(d, vector(*block[3..].first_chunk().unwrap()));
        let flags = _mm256_and_si256(_mm256_and_si256(p, q), _mm256_and_si256(r, s));
        let empty = _mm256_cmpeq_epi8(flags, _mm256_setzero_si256());
        let mut pending = !_mm256_movemask_epi8(empty) as u32;
        if pending != 0 {
            // SAFETY: both types are exactly 32 bytes with all bits valid.
            let bytes: [u8; 32] = unsafe { std::mem::transmute(flags) };
            while pending != 0 {
                let i = pending.trailing_zeros() as usize;
                if confirmed(input, start + i, bytes[i]) {
                    return true;
                }
                // Stop doing individual comparisons on repetitive or
                // punctuation-heavy text. The overlap includes any marker
                // that could have begun before the current window.
                misses += 1;
                if misses >= 8 + start / 256 {
                    return portable_marker(&input[start.saturating_sub(OVERLAP)..]);
                }
                pending &= pending - 1;
            }
        }
        if start == last {
            return false;
        }
        start = (start + 32).min(last);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinary_type_annotations_skip_exact_confirmation() {
        // An older grouping made "mber" a candidate on every annotation.
        for window in b"export const total = (x: number) => x + 12.5;".windows(4) {
            let mut groups = u8::MAX;
            for (pos, byte) in window.iter().enumerate() {
                groups &= FILTER.masks[pos][usize::from(*byte & 15)];
            }
            assert_eq!(groups, 0, "{window:?}");
        }
    }

    #[test]
    fn every_mixed_case_literal_survives_each_lane_and_final_window() {
        for &literal in MARKERS {
            let mixed: Vec<_> = literal
                .bytes()
                .enumerate()
                .map(|(i, b)| {
                    if i % 2 == 0 {
                        b.to_ascii_uppercase()
                    } else {
                        b
                    }
                })
                .collect();
            for offset in 0..64 {
                for extra in [0, 1, 31, 32, 33, 72] {
                    let mut data = vec![0x81; 96 + offset];
                    data.extend_from_slice(&mixed);
                    data.resize(data.len() + extra, 0xe2);
                    assert!(
                        super::super::marker(&data),
                        "{literal:?} at {offset}, tail {extra}"
                    );
                    let last = 96 + offset + mixed.len() - 1;
                    data[last] = b'?';
                    assert_eq!(super::super::marker(&data), portable_marker(&data));
                }
            }
        }
    }

    #[test]
    fn repetitive_false_matches_keep_the_full_remaining_scope() {
        for repeated in [b"_tok", b"sswo", b"---b", b"ecre", b"i_ke"] {
            let mut data = repeated.repeat(128);
            assert!(!super::super::marker(&data));
            for &word in MARKERS {
                for start in 0..66 {
                    let target = start..start + word.len();
                    data[target.clone()].copy_from_slice(word.as_bytes());
                    assert!(super::super::marker(&data), "{word} at {start}");
                    for i in target {
                        data[i] = repeated[i % 4];
                    }
                }
            }
        }
    }

    #[test]
    fn nibble_matches_require_the_original_bytes_and_complete_scope() {
        for &word in MARKERS {
            let mut text = vec![b'.'; 96];
            text.extend(word.bytes().map(|x| x ^ 0x10)); // preserve every low nibble
            assert!(!super::super::marker(&text));
            let (pos, _) = locate(word.as_bytes());
            if pos > 0 {
                let mut at_start = word.as_bytes()[pos..].to_vec();
                at_start.resize(128, b'.');
                assert_eq!(super::super::marker(&at_start), portable_marker(&at_start));
            }
        }
    }
}
