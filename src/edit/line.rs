//! Find exact line boundaries without a per-line index. Insertions,
//! deletions and multi-line changes still use the general diff aligner.
use memchr::{memchr_iter, memrchr, memrchr_iter};
use similar::{DiffOp, udiff::UnifiedHunkHeader};
use std::fmt::{self, Write};

/// Return the byte after exactly `count` newline bytes. An unterminated
/// final line does not imply a newline. Large skips count whole blocks and
/// only enumerate individual matches in the block containing the boundary.
pub(super) fn after_breaks(text: &str, mut count: usize) -> Option<usize> {
    if count == 0 {
        return Some(0);
    }
    if count > text.len() {
        return None;
    }
    let mut offset = 0;
    let bytes = text.as_bytes();
    const BLOCK: usize = 4096;
    while count > 128 && bytes.len() - offset > BLOCK {
        let found = memchr_iter(b'\n', &bytes[offset..offset + BLOCK]).count();
        if found >= count {
            break;
        }
        offset += BLOCK;
        count -= found;
    }
    memchr_iter(b'\n', &bytes[offset..])
        .nth(count - 1)
        .map(|i| offset + i + 1)
}

pub(super) struct Replacement<'a> {
    prefix: &'a str,
    old: &'a str,
    new: &'a str,
    tail: &'a str,
}

impl<'a> Replacement<'a> {
    /// The caller has already ruled out identical files. Find the first
    /// different byte, then go back to a common line boundary before slicing
    /// UTF-8. Accept only if both remaining suffixes are byte-identical.
    pub(super) fn find(old: &'a str, new: &'a str) -> Option<Self> {
        let (a, b) = (old.as_bytes(), new.as_bytes());
        let mut offset = 0;
        let end = a.len().min(b.len());
        while offset + 64 <= end && a[offset..offset + 64] == b[offset..offset + 64] {
            offset += 64;
        }
        while offset < end && a[offset] == b[offset] {
            offset += 1;
        }
        let start = memrchr(b'\n', &a[..offset]).map_or(0, |i| i + 1);
        let before = old[start..].split_inclusive('\n').next()?;
        let after = new[start..].split_inclusive('\n').next()?;
        let tail = &old[start + before.len()..];
        if tail != &new[start + after.len()..] {
            return None;
        }
        Some(Self {
            prefix: &old[..start],
            old: before,
            new: after,
            tail,
        })
    }

    pub(super) fn write(self, out: &mut impl Write) -> fmt::Result {
        let prefix = self.prefix.as_bytes();
        let offset = memrchr_iter(b'\n', prefix).nth(3).map_or(0, |n| n + 1);
        let start = memchr_iter(b'\n', &prefix[..offset]).count();
        let mut before = self.prefix[offset..].split_inclusive('\n');
        let mut after = self.tail.split_inclusive('\n').take(3);
        let len = before.clone().count() + 1 + after.clone().count();
        let bounds = DiffOp::Replace {
            old_index: start,
            new_index: start,
            old_len: len,
            new_len: len,
        };
        writeln!(out, "{}", UnifiedHunkHeader::new(&[bounds]))?;
        let mut row = |sign: char, line: &str| {
            out.write_char(sign)?;
            out.write_str(line)?;
            if !line.ends_with('\n') {
                out.write_str("\n\\ No newline at end of file\n")?;
            }
            Ok(())
        };
        before.try_for_each(|s| row(' ', s))?;
        row('-', self.old)?;
        row('+', self.new)?;
        after.try_for_each(|s| row(' ', s))
    }
}
