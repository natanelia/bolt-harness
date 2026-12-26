//! Classify 32 or 64 bytes at once with the same word and display rules.
//! Every block shares Screen's cross-page state.

use super::{Blocks, Result, Screen};
use std::arch::x86_64::*;

// A byte's low nibble indexes a set of allowed high nibbles. Each 16-byte
// shuffle is independent, so repeat the tables across the vector.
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

    /// Complete words spanning blocks with the ordinary page logic. A word
    /// entirely inside a block needs an exact check only after 20 word bytes.
    #[target_feature(enable = "avx512bw")]
    pub(super) fn wide64<const FINAL: bool>(&mut self, bytes: &[u8]) -> Result<Blocks> {
        const _: () = assert!(super::MIN_WORD == 20);
        let word = _mm512_broadcast_i64x4(vector(classes(true)));
        let display = _mm512_broadcast_i64x4(vector(classes(false)));
        let high = _mm512_broadcast_i64x4(vector(HIGH));
        let low = _mm512_set1_epi8(15);
        let mut suspect = 0u64;
        let mut start = 0;
        let mut credential = false;
        let (blocks, tail) = bytes.as_chunks::<64>();
        for (i, &block) in blocks.iter().enumerate() {
            // SAFETY: both types have exactly 64 bytes, no padding and no
            // invalid bit patterns. The conversion is by value.
            let input = unsafe { std::mem::transmute::<[u8; 64], __m512i>(block) };
            let top = _mm512_and_si512(_mm512_srli_epi16::<4>(input), low);
            let bits = _mm512_shuffle_epi8(high, top);
            suspect |= _mm512_testn_epi8_mask(_mm512_shuffle_epi8(display, input), bits);
            let separators = _mm512_testn_epi8_mask(_mm512_shuffle_epi8(word, input), bits);
            if separators == 0 {
                continue;
            }
            let offset = i * 64;
            let end = offset + separators.trailing_zeros() as usize;
            credential |= self.complete::<FINAL>(bytes, start, end)?;
            start = offset + 64 - separators.leading_zeros() as usize;

            // Bit j in each mask requires a run starting at byte j. Combine
            // 16 + 4, then require a preceding separator to avoid counting
            // interior suffixes. Bit zero was handled by complete above.
            let one = !separators;
            let two = one & (one >> 1);
            let four = two & (two >> 2);
            let eight = four & (four >> 4);
            let sixteen = eight & (eight >> 8);
            let mut starts = sixteen & (four >> 16) & (separators << 1);
            while starts != 0 {
                let j = starts.trailing_zeros() as usize;
                let rest = separators >> j;
                if rest == 0 {
                    // The unfinished word belongs to the next block or tail.
                    break;
                }
                let left = offset + j;
                credential |= super::token(&bytes[left..left + rest.trailing_zeros() as usize]);
                starts &= starts - 1;
            }
        }
        Ok(Blocks {
            consumed: bytes.len() - tail.len(),
            start,
            full_character_check: suspect != 0,
            credential,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_byte_in_wide_blocks_matches_the_portable_classifier() {
        if !std::arch::is_x86_feature_detected!("avx512bw") {
            return;
        }
        for lane in 0..64 {
            for byte in 0..=255u8 {
                let mut data = [b'X'; 192];
                data[64 + lane] = byte;
                let expected = Screen::default().portable::<true>(&data).unwrap();
                // SAFETY: this process supports AVX-512BW.
                let actual = unsafe { Screen::default().wide64::<true>(&data) }.unwrap();
                assert_eq!(actual, expected, "lane {lane}, byte {byte}");
            }
        }
    }

    #[test]
    fn complete_and_unfinished_runs_match_at_each_offset_and_length() {
        if !std::arch::is_x86_feature_detected!("avx512bw") {
            return;
        }
        for lane in 0..64 {
            for len in 4..=132 {
                for prefix in [b"AkIa".as_slice(), b"abcJ123456", b"part-"] {
                    let mut data = [b'.'; 256];
                    let word = &mut data[lane..lane + len];
                    word.fill(b'Y');
                    let n = len.min(prefix.len());
                    word[..n].copy_from_slice(&prefix[..n]);
                    let expected = Screen::default().portable::<true>(&data).unwrap();
                    // SAFETY: this process supports AVX-512BW.
                    let actual = unsafe { Screen::default().wide64::<true>(&data) }.unwrap();
                    assert_eq!(actual, expected, "lane {lane}, length {len}");
                }
            }
        }
    }

    #[test]
    fn an_internal_run_after_a_harmless_one_still_gets_checked() {
        if !std::arch::is_x86_feature_detected!("avx512bw") {
            return;
        }
        for lane in 0..=21 {
            let mut data = [b'.'; 64];
            data[lane + 1..lane + 21].fill(b'L');
            data[lane + 22..lane + 42].copy_from_slice(b"AkiaABCDEFGHIJKLMNOP");
            let expected = Screen::default().portable::<true>(&data).unwrap();
            assert!(expected.credential);
            // SAFETY: this process supports AVX-512BW.
            let actual = unsafe { Screen::default().wide64::<true>(&data) }.unwrap();
            assert_eq!(actual, expected);
        }
    }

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
