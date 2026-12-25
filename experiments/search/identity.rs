use ring::digest::{Context, SHA256};
use sha2::{Digest, Sha256};
use std::{hint::black_box as observed, time::Instant};
fn main() {
    let data: Vec<u8> = (0..32 * 1024 * 1024usize)
        .map(|i| 32 + (((i * 97) ^ (i >> 8)) % 92) as u8)
        .collect();
    println!("bytes,files,trial,order,sha2_ns,ring_ns");
    let rounds = std::env::args().nth(1).unwrap().parse::<usize>().unwrap();
    for (width, files) in [
        (512usize, 8192usize),
        (8192, 1024),
        (4 * 1024 * 1024, 1),
        (32 * 1024 * 1024, 1),
    ] {
        let body = &data[..width * files];
        let mut header = [0u8; 65];
        header[..9].copy_from_slice(b"path/name");
        let header = observed(&header);
        let version = |ring: bool| {
            let start = Instant::now();
            let output: [u8; 32] = if ring {
                let mut state = Context::new(&SHA256);
                for item in observed(body).chunks_exact(width) {
                    state.update(&header[..1]);
                    state.update(&header[1..9]);
                    state.update(&header[9..33]);
                    state.update(&header[33..41]);
                    state.update(&header[41..49]);
                    state.update(&header[49..53]);
                    state.update(&header[53..61]);
                    for page in item.chunks(65536) {
                        state.update(page);
                    }
                }
                observed(state.finish()).as_ref().try_into().unwrap()
            } else {
                let mut state = Sha256::new();
                for item in observed(body).chunks_exact(width) {
                    state.update(&header[..1]);
                    state.update(&header[1..9]);
                    state.update(&header[9..33]);
                    state.update(&header[33..41]);
                    state.update(&header[41..49]);
                    state.update(&header[49..53]);
                    state.update(&header[53..61]);
                    for page in item.chunks(65536) {
                        state.update(page);
                    }
                }
                observed(state.finalize()).into()
            };
            (start.elapsed().as_nanos(), output)
        };
        for trial in 0..=rounds {
            let (a, b) = if trial % 2 == 0 {
                (version(false), version(true))
            } else {
                let b = version(true);
                (version(false), b)
            };
            assert_eq!(a.1, b.1);
            println!(
                "{width},{files},{trial},{},{},{}",
                if trial % 2 == 0 { "sha2" } else { "ring" },
                a.0,
                b.0
            );
        }
    }
}
