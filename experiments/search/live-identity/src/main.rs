//! Local data-source revision experiment. Synthetic bytes only. Compare
//! the cost of retaining the current SHA-256 revision when the independent
//! equality walk uses BLAKE3, against changing the wire revision as well.
use blake3::Hasher;
use sha2::{Digest, Sha256};
use std::{hint::black_box as observe, time::Instant};

type Id = [u8; 32];

fn run<const MODE: usize>(data: &[u8], width: usize) -> (u128, Id, Id) {
    let mark = Instant::now();
    let mut exposed = [0; 32];
    let mut compared = [0; 32];
    let meta = [0x61u8; 61];
    for pass in 0..2 {
        let mut canonical = Sha256::new();
        let mut matching = Hasher::new();
        let mut put = |bytes: &[u8]| {
            if MODE == 0 || MODE == 1 && pass == 0 {
                canonical.update(bytes);
            }
            if MODE != 0 {
                matching.update(bytes);
            }
        };
        for file in observe(data).chunks_exact(width) {
            for (lo, hi) in [
                (0, 1),
                (1, 9),
                (9, 33),
                (33, 41),
                (41, 49),
                (49, 53),
                (53, 61),
            ] {
                put(&meta[lo..hi]);
            }
            let mut page = if pass == 0 { 65536 - 256 } else { 65536 };
            let mut from = 0;
            while from < width {
                if from == 0 {
                    page = 65536;
                }
                let end = (from + page).min(width);
                put(&file[from..end]);
                from = end;
                if pass == 0 {
                    page = 65536 - 256;
                }
            }
        }
        if pass == 0 {
            exposed = if MODE == 2 {
                *matching.finalize().as_bytes()
            } else {
                canonical.finalize().into()
            };
            compared = if MODE == 0 {
                exposed
            } else {
                *matching.finalize().as_bytes()
            };
        } else {
            let check: Id = if MODE == 0 {
                canonical.finalize().into()
            } else {
                *matching.finalize().as_bytes()
            };
            assert_eq!(observe(compared), observe(check));
        }
    }
    (mark.elapsed().as_nanos(), exposed, compared)
}

fn main() {
    let n: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    let source: Vec<u8> = (0..32 * 1024 * 1024usize)
        .map(|i| 32 + (((i * 97) ^ (i >> 8)) % 92) as u8)
        .collect();
    let orders = [
        [0, 1, 2],
        [1, 2, 0],
        [2, 0, 1],
        [1, 0, 2],
        [0, 2, 1],
        [2, 1, 0],
    ];
    println!("files,bytes_each,pair,order,sha_ns,retained_ns,both_ns");
    for (count, width) in [(8192, 512), (1024, 8192), (1, 4 << 20), (1, 32 << 20)] {
        let data = &source[..count * width];
        for i in 0..=n {
            let order = orders[i % orders.len()];
            let mut times = [(0, [0; 32], [0; 32]); 3];
            for arm in order {
                times[arm] = match arm {
                    0 => run::<0>(data, width),
                    1 => run::<1>(data, width),
                    _ => run::<2>(data, width),
                };
            }
            assert_eq!(times[0].1, times[1].1);
            assert_eq!(times[1].2, times[2].1);
            println!(
                "{count},{width},{i},{}{}{},{}",
                order[0],
                order[1],
                order[2],
                format_args!("{},{},{}", times[0].0, times[1].0, times[2].0)
            );
        }
    }
}
