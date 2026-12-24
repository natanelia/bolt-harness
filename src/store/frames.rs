//! A frame must fit in memory for the reducer to borrow its JSON body.
//! Keep a single sliding window and only grow it to the largest frame seen.
//! A short file according to the pinned length is a read error. A short
//! final frame at that length is handed intact to the recovery classifier.
use super::{FRAME_LIMIT, HEADER, MAGIC, Problem, Result, damaged};
use std::io::Read;

const WINDOW: usize = 16 * 1024;

pub(super) struct Frames<R> {
    reader: R,
    left: usize,
    page: Vec<u8>,
    start: usize,
    end: usize,
}

impl<R: Read> Frames<R> {
    pub(super) fn new(reader: R, length: usize) -> Self {
        Self {
            reader,
            left: length,
            page: Vec::new(),
            start: 0,
            end: 0,
        }
    }

    pub(super) fn is_empty(&self) -> bool {
        self.left == 0
    }

    fn fill(&mut self, need: usize) -> Result<()> {
        let have = self.end - self.start;
        if have >= need {
            return Ok(());
        }
        let size = need.max(WINDOW).max(self.page.len()).min(self.left);
        self.page.copy_within(self.start..self.end, 0);
        if size > self.page.len() {
            self.page
                .try_reserve_exact(size - self.page.len())
                .map_err(|_| Problem::exhausted("Not enough memory for a journal frame."))?;
            self.page.resize(size, 0);
        }
        self.reader
            .read_exact(&mut self.page[have..size])
            .map_err(|_| damaged())?;
        self.start = 0;
        self.end = size;
        Ok(())
    }

    pub(super) fn next(&mut self) -> Result<&[u8]> {
        if self.left == 0 {
            return Err(damaged());
        }
        self.fill(HEADER.min(self.left))?;
        let take = if self.left < HEADER {
            self.left
        } else {
            let len = body_len(&self.page[self.start..self.end])?;
            (HEADER + len + 4).min(self.left)
        };
        self.fill(take)?;
        let begin = self.start;
        self.start += take;
        self.left -= take;
        Ok(&self.page[begin..self.start])
    }
}

fn body_len(header: &[u8]) -> Result<usize> {
    let size = u32::from_le_bytes(header[8..12].try_into().unwrap()) as usize;
    if size > FRAME_LIMIT {
        return Err(damaged());
    }
    Ok(size)
}

pub(super) fn decode<'a>(data: &'a [u8], seq: u32, previous: &[u8; 32]) -> Result<&'a [u8]> {
    if data.len() < HEADER + 4
        || &data[..4] != MAGIC
        || data[4..8] != seq.to_le_bytes()
        || data[12..HEADER] != *previous
        || data.len() != HEADER + body_len(data)? + 4
    {
        return Err(damaged());
    }
    let end = data.len() - 4;
    if crc32fast::hash(&data[..end]).to_le_bytes() != data[end..] {
        return Err(damaged());
    }
    Ok(&data[HEADER..end])
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::{chain, encode_frame, watermark};
    use std::io::{ErrorKind, Result as IoResult};

    struct Chunked<'a> {
        bytes: &'a [u8],
        chunk: usize,
        calls: usize,
    }
    impl Read for Chunked<'_> {
        fn read(&mut self, dst: &mut [u8]) -> IoResult<usize> {
            self.calls += 1;
            if self.calls.is_multiple_of(17) {
                return Err(ErrorKind::Interrupted.into());
            }
            let len = self.chunk.min(dst.len());
            self.bytes.read(&mut dst[..len])
        }
    }

    #[test]
    fn sliding_window_reassembles_short_and_interrupted_reads() {
        let mut bytes = vec![];
        let mut prev = [0; 32];
        let sizes = [WINDOW - HEADER - 6, 24, WINDOW + 400, 1, 1, WINDOW * 2];
        for (seq, size) in sizes.into_iter().enumerate() {
            let frame = encode_frame(&"x".repeat(size), seq as u32 + 1, &prev).unwrap();
            prev = chain(&frame);
            bytes.extend(frame);
        }
        for chunk in [1, 2, 5, 13, WINDOW, usize::MAX] {
            let mut frames = Frames::new(
                Chunked {
                    bytes: &bytes,
                    chunk,
                    calls: 0,
                },
                bytes.len(),
            );
            let mut prev = [0; 32];
            for (seq, size) in sizes.into_iter().enumerate() {
                let raw = frames.next().unwrap();
                let body = decode(raw, seq as u32 + 1, &prev).unwrap();
                assert_eq!(body.len(), size + 2);
                prev = chain(raw);
            }
            assert!(frames.is_empty());
            assert!(frames.next().is_err());
            assert!(frames.reader.bytes.is_empty());
        }
    }

    #[test]
    fn only_eof_at_the_pinned_length_can_be_torn() {
        let a = encode_frame(&"a".repeat(WINDOW - HEADER - 12), 1, &[0; 32]).unwrap();
        let prev = chain(&a);
        let b = encode_frame(&"b".repeat(100), 2, &prev).unwrap();
        let bytes = [a.as_slice(), b.as_slice()].concat();
        for tail in 1..b.len() {
            let input = &bytes[..a.len() + tail];
            let mut frames = Frames::new(input, input.len());
            assert_eq!(frames.next().unwrap(), a);
            let raw = frames.next().unwrap();
            assert_eq!(raw, &b[..tail]);
            assert!(decode(raw, 2, &prev).is_err());
            assert!(watermark::truncated(raw, 2, &prev));
            assert!(frames.is_empty());

            let mut short = Frames::new(input, bytes.len());
            assert!(short.next().is_err() || short.next().is_err());
        }
        for pos in [0, 4, 8, 12, HEADER, b.len() - 1] {
            let mut corrupt = b.clone();
            corrupt[pos] ^= 128;
            assert!(decode(&corrupt, 2, &prev).is_err());
        }
    }

    #[test]
    fn reject_an_oversized_length_before_growing_the_buffer() {
        let mut bytes = vec![0; WINDOW];
        bytes[8..12].copy_from_slice(&u32::MAX.to_le_bytes());
        let mut frames = Frames::new(&bytes[..], super::super::LIMIT);
        assert!(frames.next().is_err());
        assert!(frames.page.capacity() <= WINDOW);
    }

    #[test]
    fn one_read_for_small_journals_and_bounded_capacity_for_many_large_frames() {
        for (count, body) in [(16, 200), (192, 20 * 1024), (5, FRAME_LIMIT - 2)] {
            let frame = encode_frame(&"x".repeat(body), 1, &[0; 32]).unwrap();
            let bytes = frame.repeat(count);
            let mut frames = Frames::new(
                Chunked {
                    bytes: &bytes,
                    chunk: usize::MAX,
                    calls: 0,
                },
                bytes.len(),
            );
            for _ in 0..count {
                assert_eq!(frames.next().unwrap(), frame);
            }
            assert!(frames.is_empty());
            assert!(frames.page.capacity() <= WINDOW.max(frame.len()));
            if bytes.len() <= WINDOW {
                assert_eq!(frames.reader.calls, 1);
            }
        }
    }
}
