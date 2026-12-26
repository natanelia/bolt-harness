//! Time the first pass's file-body updates only. No file I/O, text screening,
//! range extraction or second pass. Trial zero is a warm-up at each size.
use std::{hint::black_box, time::Instant};

const PAGE: usize = 64 * 1024;
const CURRENT: usize = PAGE - 256; // Fresh bytes after the first ASCII window.
const BLOCK: usize = 16 * 1024;

// Preserve every original input window. Copy only fragments of a block.
fn coalesce(h: &mut blake3::Hasher, pending: &mut Vec<u8>, mut input: &[u8]) {
    if !pending.is_empty() {
        let take = (BLOCK - pending.len()).min(input.len());
        pending.extend_from_slice(&input[..take]);
        input = &input[take..];
        if pending.len() < BLOCK {
            return;
        }
        h.update(pending);
        pending.clear();
    }
    let (whole, tail) = input.split_at(input.len() / BLOCK * BLOCK);
    if !whole.is_empty() {
        h.update(whole);
    }
    pending.extend_from_slice(tail);
}

fn measure<const STEP: usize, const MERGE: bool>(data: &[u8], expected: blake3::Hash) -> u128 {
    let data = black_box(data);
    let start = Instant::now();
    let mut h = blake3::Hasher::new();
    let mut pending = Vec::with_capacity(if MERGE { BLOCK } else { 0 });
    let (first, rest) = data.split_at(PAGE);
    h.update(first);
    for fresh in rest.chunks(STEP) {
        if MERGE {
            coalesce(&mut h, &mut pending, fresh);
        } else {
            h.update(fresh);
        }
    }
    if !pending.is_empty() {
        h.update(&pending);
    }
    drop(pending);
    let digest = black_box(h.finalize());
    let ns = start.elapsed().as_nanos();
    assert_eq!(h.count(), data.len() as u64);
    assert_eq!(digest, expected);
    ns
}

fn main() {
    let repeats: usize = std::env::args()
        .nth(1)
        .expect("pass measured rounds")
        .parse()
        .unwrap();
    assert!(repeats > 0);
    let data: Vec<u8> = (0..32 * 1024 * 1024usize)
        .map(|i| 32 + (((i * 97) ^ (i >> 8)) % 92) as u8)
        .collect();
    let mut state = 0x92ca_31b5_u32;
    println!("mib,trial,order,current_ns,aligned_ns,coalesced_ns,blake3");
    for mib in [1, 8, 32] {
        let input = &data[..mib * 1024 * 1024];
        let expected = blake3::hash(input);
        // Shuffle all six orders per measured block. Warm up separately.
        let mut orders = [
            [0, 1, 2],
            [0, 2, 1],
            [1, 0, 2],
            [1, 2, 0],
            [2, 0, 1],
            [2, 1, 0],
        ];
        for trial in 0..=repeats {
            if trial % 6 == 1 {
                for i in (1..orders.len()).rev() {
                    state ^= state << 13;
                    state ^= state >> 17;
                    state ^= state << 5;
                    orders.swap(i, state as usize % (i + 1));
                }
            }
            let order = if trial == 0 {
                [0, 1, 2]
            } else {
                orders[(trial - 1) % 6]
            };
            let mut ns = [0; 3];
            for arm in order {
                ns[arm] = match arm {
                    0 => measure::<CURRENT, false>(input, expected),
                    1 => measure::<PAGE, false>(input, expected),
                    2 => measure::<CURRENT, true>(input, expected),
                    _ => unreachable!(),
                };
            }
            println!(
                "{mib},{trial},{}{}{},{},{},{},{expected}",
                order[0], order[1], order[2], ns[0], ns[1], ns[2]
            );
        }
    }
}
