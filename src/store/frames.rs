//! A frame must fit in memory for the reducer to borrow its JSON body.
//! Keep a single sliding window and only grow it to the largest frame seen.
//! A short file according to the pinned length is a read error. A short
//! final frame at that length is handed intact to the recovery classifier.
use super::{FRAME_LIMIT, HEADER, MAGIC, Problem, Result, damaged};
use std::io::{self, Read, Write};

const WINDOW: usize = 16 * 1024;

// Charge the encoded bytes, including JSON escapes. Reserve the checksum
// before growing so appending it cannot double a full allocation.
const CRC: usize = 4;
struct Encoder {
    bytes: Vec<u8>,
    end: usize,
}

impl Encoder {
    fn new(end: usize, mut bytes: Vec<u8>) -> Result<Self> {
        bytes.clear();
        let mut writer = Self { bytes, end };
        let initial = (end + CRC).min(512);
        if writer.bytes.capacity() < initial {
            writer.grow(initial).map_err(|_| memory())?;
        }
        Ok(writer)
    }

    fn serialize(&mut self, record: &impl serde::Serialize, full: fn() -> Problem) -> Result<()> {
        serde_json::to_writer(self, record).map_err(|error| match error.io_error_kind() {
            Some(io::ErrorKind::FileTooLarge) => full(),
            Some(io::ErrorKind::OutOfMemory) => memory(),
            _ => damaged(),
        })
    }

    #[cold]
    fn grow(&mut self, need: usize) -> io::Result<()> {
        let capacity = self.bytes.capacity();
        let next = (capacity + capacity / 2).max(need).min(self.end + CRC);
        self.bytes
            .try_reserve_exact(next - self.bytes.len())
            .map_err(|_| io::ErrorKind::OutOfMemory.into())
    }
}

impl Write for Encoder {
    #[inline]
    fn write_all(&mut self, buf: &[u8]) -> io::Result<()> {
        if buf.len() > self.end - self.bytes.len() {
            return Err(io::ErrorKind::FileTooLarge.into());
        }
        let need = self.bytes.len() + buf.len() + CRC;
        if need > self.bytes.capacity() {
            self.grow(need)?;
        }
        self.bytes.extend_from_slice(buf);
        Ok(())
    }

    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.write_all(buf)?;
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

pub(super) fn check_delivery_space(record: &impl serde::Serialize) -> Result<()> {
    struct Space(usize);
    impl Write for Space {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
            self.0 = self
                .0
                .checked_sub(bytes.len())
                .ok_or(io::ErrorKind::FileTooLarge)?;
            Ok(bytes.len())
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
    serde_json::to_writer(Space(FRAME_LIMIT - 128 * 1024), record).map_err(|error| {
        if error.io_error_kind() == Some(io::ErrorKind::FileTooLarge) {
            Problem::exhausted("Receipt space is low. Stopped before the next model request.")
        } else {
            damaged()
        }
    })
}

fn full() -> Problem {
    Problem::exhausted("The task journal reached its quota.")
}

fn oversized() -> Problem {
    Problem::exhausted("Journal frame exceeds its quota.")
}

fn memory() -> Problem {
    Problem::exhausted("Not enough memory for a journal frame.")
}

/// Use the same serializer as the frame writer. Delivery and withholding
/// can add issues after preparation, so bound the complete receipt by the
/// journal allowance. Preserve the digest domain and exact JSON bytes.
fn digest(domain: &str, receipt: &impl serde::Serialize, scratch: Vec<u8>) -> Result<String> {
    let mut writer = Encoder::new(super::LIMIT - CRC, scratch)?;
    writer.serialize(receipt, full)?;
    Ok(crate::problem::digest(domain, &[&writer.bytes]))
}

pub(super) fn receipt_digest(domain: &str, receipt: &super::Receipt) -> Result<String> {
    digest(domain, receipt, Vec::new())
}

pub(super) fn encode(
    record: &impl serde::Serialize,
    seq: u32,
    previous: &[u8; 32],
    remaining: usize,
) -> Result<Vec<u8>> {
    let space = remaining
        .checked_sub(HEADER + CRC)
        .filter(|n| *n > 0)
        .ok_or_else(full)?;
    let mut writer = Encoder::new(HEADER + FRAME_LIMIT.min(space), Vec::new())?;
    writer.bytes.extend_from_slice(MAGIC);
    writer.bytes.extend_from_slice(&seq.to_le_bytes());
    writer.bytes.extend_from_slice(&[0; 4]);
    writer.bytes.extend_from_slice(previous);
    writer.serialize(record, if space < FRAME_LIMIT { full } else { oversized })?;
    let mut bytes = writer.bytes;
    let length = bytes.len() - HEADER;
    bytes[8..12].copy_from_slice(&(length as u32).to_le_bytes());
    bytes.extend_from_slice(&crc32fast::hash(&bytes).to_le_bytes());
    Ok(bytes)
}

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

    // Only the last complete frame can donate the input window. A delivery
    // may still have a withholding record or a torn tail waiting in the page.
    fn scratch(&mut self) -> Vec<u8> {
        if self.is_empty() {
            std::mem::take(&mut self.page)
        } else {
            Vec::new()
        }
    }

    pub(super) fn receipt_digest(
        &mut self,
        domain: &str,
        receipt: &super::Receipt,
    ) -> Result<String> {
        digest(domain, receipt, self.scratch())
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
    fn long_chat_delivery_guard_counts_escaped_bytes_and_leaves_a_writable_frame() {
        let near = "\0".repeat(FRAME_LIMIT / 7);
        super::check_delivery_space(&"x".repeat(near.len())).unwrap();
        let error = super::check_delivery_space(&near).unwrap_err();
        assert_eq!(error.status, crate::problem::Status::Exhausted);
        encode_frame(&near, 1, &[0; 32]).unwrap();
    }

    #[test]
    fn frame_and_journal_limits_stop_the_serializer_before_a_write() {
        use crate::{
            problem::Status,
            store::{Journal, LIMIT},
        };
        use serde::ser::{Serialize, SerializeSeq, Serializer};
        use std::{cell::Cell, fs};

        // Record how far a streaming producer gets before the sink refuses
        // its next chunk. JSON escaping expands each byte sixfold.
        struct Counting(Cell<usize>);
        impl Serialize for Counting {
            fn serialize<S: Serializer>(
                &self,
                serializer: S,
            ) -> std::result::Result<S::Ok, S::Error> {
                let mut seq = serializer.serialize_seq(None)?;
                let part = "\0".repeat(1024);
                for _ in 0..256 {
                    self.0.set(self.0.get() + 1);
                    seq.serialize_element(&part)?;
                }
                seq.end()
            }
        }

        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("small.bolt");
        let mut journal = Journal {
            file: cap_std::fs::File::from_std(fs::File::create_new(&path).unwrap()),
            pending_directory: None,
            seq: 0,
            previous: [0; 32],
            written: 0,
        };
        let record = Counting(Cell::new(0));
        for (seq, size, calls) in [
            (0, 0, 128),
            (1, LIMIT - HEADER - 8, 1),
            // Small records may cross the former record-count cutoff.
            // The frame byte ceiling must still stop this producer.
            (192, 192 * (HEADER + 8), 128),
            (1, LIMIT, 0),
        ] {
            record.0.set(0);
            journal.seq = seq;
            journal.written = size;
            let err = journal.append_value(&record, false).unwrap_err();
            assert_eq!(err.status, Status::Exhausted);
            assert_eq!(journal.seq, seq);
            assert_eq!(journal.written, size);
            assert_eq!(journal.previous, [0; 32]);
            assert_eq!(fs::metadata(&path).unwrap().len(), 0);
            assert_eq!(record.0.get(), calls, "seq={seq}, bytes={size}");
        }
        journal.written = LIMIT - (HEADER + 4 + 5);
        journal.append_value(&"end", false).unwrap();
        assert_eq!(journal.written, LIMIT);
        let bytes = fs::read(path).unwrap();
        assert_eq!(decode(&bytes, 2, &[0; 32]).unwrap(), br#""end""#);
    }

    #[test]
    fn reuse_only_a_fully_consumed_window_for_receipt_digests() {
        use crate::problem::hash_json;
        for size in [1, WINDOW, FRAME_LIMIT / 2] {
            let value = ("a\nβ\r\\\"", vec![true, false], "x".repeat(size));
            let first = encode_frame(&value, 1, &[0; 32]).unwrap();
            let prev = chain(&first);
            let last = encode_frame(&"later", 2, &prev).unwrap();
            for tail in [1, last.len()] {
                let input = [first.as_slice(), &last[..tail]].concat();
                let mut data = Frames::new(&input[..], input.len());
                assert_eq!(data.next().unwrap(), first);
                let ptr = data.page.as_ptr();
                let spare = data.scratch();
                assert_eq!(spare.capacity(), 0);
                assert_eq!(
                    digest("bolt.delivery/1", &value, spare).unwrap(),
                    hash_json("bolt.delivery/1", &value)
                );
                let raw = data.next().unwrap();
                assert_eq!(raw, &last[..tail]);
                if tail == 1 {
                    assert!(watermark::truncated(raw, 2, &prev));
                    continue;
                }
                assert_eq!(decode(raw, 2, &prev).unwrap(), br#""later""#);
                let spare = data.scratch();
                assert_eq!(spare.as_ptr(), ptr);
                assert_eq!(data.page.capacity(), 0);
                assert_eq!(
                    digest("bolt.withheld/1", &value, spare).unwrap(),
                    hash_json("bolt.withheld/1", &value)
                );
                assert!(data.next().is_err());
            }
        }
    }

    #[test]
    fn framing_respects_the_last_byte_and_preserves_the_exact_json() {
        let s = "\n".repeat((FRAME_LIMIT - 2) / 2);
        let f = encode_frame(&s, 1, &[0; 32]).unwrap();
        assert_eq!(f.len(), HEADER + FRAME_LIMIT + 4);
        assert_eq!(
            decode(&f, 1, &[0; 32]).unwrap(),
            serde_json::to_vec(&s).unwrap()
        );
        let e = encode_frame(&(s + "x"), 1, &[0; 32]).unwrap_err();
        assert_eq!(e.status, crate::problem::Status::Exhausted);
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
        for (count, body) in [
            (16, 200),
            (513, 128),
            (192, 20 * 1024),
            (5, FRAME_LIMIT - 2),
        ] {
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
