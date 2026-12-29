//! Two portable 16-byte blocks at once. Only byte classification changes.
//! Both halves use the same complete-word and cross-page logic as Screen.

use super::{Blocks, Result, Screen};
use std::arch::x86_64::*;

// A byte's low nibble indexes a set of allowed high nibbles. AVX2 shuffles
// each 16-byte half independently, so repeat every table in the upper half.
const fn classes(word: bool) -> [u8; 32] {
    let mut table = [0u8; 32];
    let mut b = 0u8;
    while b < 128 {
        let allowed = if word {
            b.is_ascii_alphanumeric() || matches!(b, b'_' | b'+' | b'-' | b'/')
        } else {
            !b.is_ascii_control() || matches!(b, b'\r' | b'\n' | b'\t')
        };
        if allowed {
            let i = (b & 15) as usize;
            table[i] |= 1 << (b >> 4);
            table[i + 16] = table[i];
        }
        b += 1;
    }
    table
}

const HIGH: [u8; 32] = [
    1, 2, 4, 8, 16, 32, 64, 128, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 4, 8, 16, 32, 64, 128, 0, 0, 0, 0,
    0, 0, 0, 0,
];

#[inline]
pub(super) fn vector(bytes: [u8; 32]) -> __m256i {
    // SAFETY: both types contain exactly 32 bytes without padding. Every
    // bit pattern is valid. Passing by value requires no aligned reference.
    unsafe { std::mem::transmute(bytes) }
}

impl Screen {
    #[target_feature(enable = "avx2")]
    pub(super) fn wide<const FINAL: bool>(&mut self, bytes: &[u8]) -> Result<Blocks> {
        const WORD: [u8; 32] = classes(true);
        const DISPLAY: [u8; 32] = classes(false);
        let word = vector(WORD);
        let display = vector(DISPLAY);
        let high = vector(HIGH);
        let zero = _mm256_setzero_si256();
        let low = _mm256_set1_epi8(15);
        let mut suspect = zero;
        let mut start = 0;
        let mut credential = false;
        let (blocks, tail) = bytes.as_chunks::<32>();
        for (i, &block) in blocks.iter().enumerate() {
            let input = vector(block);
            // Mask away the adjacent byte after the 16-bit shift. Every
            // non-ASCII byte is a separator and requests full UTF-8 checks.
            let top = _mm256_and_si256(_mm256_srli_epi16::<4>(input), low);
            let bits = _mm256_shuffle_epi8(high, top);
            let plain = _mm256_and_si256(_mm256_shuffle_epi8(display, input), bits);
            let words = _mm256_and_si256(_mm256_shuffle_epi8(word, input), bits);
            suspect = _mm256_or_si256(suspect, _mm256_cmpeq_epi8(plain, zero));
            let mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(words, zero)) as u32;

            // A 20-byte word could hide inside a 32-byte block. Complete
            // both halves independently, in order, just like portable().
            for shift in [0, 16] {
                let separators = (mask >> shift) as u16;
                if separators != 0 {
                    let offset = i * 32 + shift;
                    let end = offset + separators.trailing_zeros() as usize;
                    credential |= self.complete::<FINAL>(bytes, start, end)?;
                    start = offset + 16 - separators.leading_zeros() as usize;
                }
            }
        }
        Ok(Blocks {
            consumed: bytes.len() - tail.len(),
            start,
            full_character_check: _mm256_movemask_epi8(suspect) != 0,
            credential,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn byte_flags_match_the_portable_path_in_both_halves() {
        if !std::arch::is_x86_feature_detected!("avx2") {
            return;
        }
        // A single inserted byte in an unbroken word makes a separator
        // observable in the start position, independently of display safety.
        for lane in 0..32 {
            for byte in 0..=255u8 {
                let mut data = [b'X'; 96];
                data[32 + lane] = byte;
                let reference = Screen::default().portable::<true>(&data).unwrap();
                // SAFETY: AVX2 availability was checked above.
                let actual = unsafe { Screen::default().wide::<true>(&data) }.unwrap();
                assert_eq!(actual, reference, "lane {lane}, byte {byte}");
            }
        }
    }
}
