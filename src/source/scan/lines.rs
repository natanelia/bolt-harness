//! A bounded set of one-file excerpts. Visit them in file order, retain
//! only requested bytes and return them in the caller's original order.
use super::{Page, Problem, Result, Value, json, memchr_iter};

struct Part {
    start: u64,
    end: u64,
    request: usize,
    offset: Option<usize>,
    text: String,
}

pub(super) struct Lines {
    parts: Vec<Part>,
    next: usize,
    left: usize,
    exhausted: bool,
}

fn syntax() -> Problem {
    Problem::blocked(
        "Use 1–8 disjoint LINE or START-END ranges, e.g. 7,20-24. Up to 200 lines each.",
    )
}

impl Lines {
    pub fn parse(raw: &str, bytes: usize) -> Result<Self> {
        let mut parts = Vec::new();
        if raw.len() > 384 {
            return Err(syntax());
        }
        for (request, selector) in raw.split(',').enumerate() {
            if request >= 8 {
                return Err(syntax());
            }
            let (start, end) = crate::edit::line_bounds(selector).ok_or_else(syntax)?;
            if end < start || end - start >= 200 {
                return Err(syntax());
            }
            parts.push(Part {
                start: start as u64,
                end: end as u64,
                request,
                offset: None,
                text: String::new(),
            });
        }
        parts.sort_unstable_by_key(|r| r.start);
        if parts.windows(2).any(|pair| pair[0].end >= pair[1].start) {
            return Err(syntax());
        }
        Ok(Self {
            parts,
            next: 0,
            left: bytes,
            exhausted: false,
        })
    }

    pub fn pending(&self) -> bool {
        !self.exhausted && self.next < self.parts.len()
    }

    /// `through` is the line number at the next byte. A newline exactly
    /// at a page boundary does not imply another line at the end of file.
    pub fn collect(&mut self, offset: usize, mut line: u64, through: u64, text: &str, last: bool) {
        if !self.pending() {
            return;
        }
        let mut at = 0;
        if offset == 0 && last && text.is_empty() && self.parts[0].end == 1 {
            self.parts[0].offset = Some(0);
            self.next = 1;
            return;
        }
        while let Some(part) = self.parts.get_mut(self.next) {
            if part.start > through || at == text.len() {
                break;
            }
            if part.offset.is_none() {
                if part.start > line {
                    let skip = (part.start - line - 1) as usize;
                    let Some(n) = memchr_iter(b'\n', &text.as_bytes()[at..]).nth(skip) else {
                        break;
                    };
                    at += n + 1;
                    if at == text.len() {
                        break;
                    }
                    line = part.start;
                }
                part.offset = Some(offset + at);
            }
            let (end, done) = if part.end < through {
                let Some(n) =
                    memchr_iter(b'\n', &text.as_bytes()[at..]).nth((part.end - line) as usize)
                else {
                    break;
                };
                (at + n + 1, true)
            } else {
                (
                    text.len(),
                    last && part.end == through && !text.ends_with('\n'),
                )
            };
            let chunk = &text[at..end];
            let Some(left) = self.left.checked_sub(chunk.len()) else {
                // Continue screening and rechecking the file. No partial
                // portion may be returned, even when the first ranges fit.
                self.exhausted = true;
                break;
            };
            self.left = left;
            part.text.push_str(chunk);
            if !done {
                break;
            }
            line = part.end + 1;
            at = end;
            self.next += 1;
        }
    }

    pub fn page(&self, path: &str) -> Result<Page> {
        if self.exhausted {
            return Err(Problem::exhausted(
                "Selected lines exceed the combined read limit. No excerpts returned.",
            ));
        }
        if self.next != self.parts.len() {
            return Err(Problem::partial(
                "A requested line is past the end of this file. No excerpts returned.",
            ));
        }
        let mut ordered: Vec<_> = self.parts.iter().collect();
        ordered.sort_unstable_by_key(|r| r.request);
        let mut text = String::new();
        let mut result = Vec::with_capacity(ordered.len());
        for part in ordered {
            let begin = part.offset.expect("complete line range");
            let end = begin + part.text.len();
            text.push_str(&format!(
                "\n{path} · lines {}–{} · byte {begin} to {end}\n",
                part.start, part.end
            ));
            text.push_str(&part.text);
            result.push(json!({"path":path, "start":part.start, "end":part.end,
                            "offset":begin, "next_offset":end, "text":part.text}));
        }
        Ok(Page {
            text,
            value: Value::Array(result),
            cursor: None,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::source::scan::newlines;

    fn collect(parts: &[&str], wanted: &str, bytes: usize) -> Result<Page> {
        let mut selected = Lines::parse(wanted, bytes)?;
        let mut line = 1;
        let mut offset = 0;
        for (i, part) in parts.iter().enumerate() {
            let through = line + newlines(part);
            selected.collect(offset, line, through, part, i + 1 == parts.len());
            line = through;
            offset += part.len();
        }
        selected.page("x.ts")
    }

    #[test]
    fn exact_reads_agree_with_whole_file_slices_at_every_pair_of_boundaries() {
        let data = "aβ\n\r\none\n\n🔍 two\r\nx\u{301}y\nfin";
        let lines = data.split_inclusive('\n').collect::<Vec<_>>();
        let cuts = data
            .char_indices()
            .map(|(n, _)| n)
            .filter(|n| *n > 0)
            .collect::<Vec<_>>();
        for spec in ["7,3,1", "2-3,4-6", "1-7", "5", "4,1-2,7", "7,5-6,3-4,1-2"] {
            let expected = spec
                .split(',')
                .map(|raw| {
                    let (start, end) = crate::edit::line_bounds(raw).unwrap();
                    let text = lines[start - 1..end].concat();
                    let offset = lines[..start - 1].concat().len();
                    json!({"path":"x.ts","start":start,"end":end,"offset":offset,
                       "next_offset":offset+text.len(),"text":text})
                })
                .collect::<Vec<_>>();
            let exact = expected
                .iter()
                .map(|r| r["text"].as_str().unwrap().len())
                .sum();
            for (i, &a) in cuts.iter().enumerate() {
                for &b in &cuts[i + 1..] {
                    let pages = [&data[..a], &data[a..b], &data[b..]];
                    let answer = collect(&pages, spec, exact).unwrap();
                    assert_eq!(answer.value, json!(&expected), "{spec}, {a}, {b}");
                    assert!(answer.cursor.is_none());
                    assert!(collect(&pages, spec, exact - 1).is_err());
                }
            }
        }
    }

    #[test]
    fn exact_range_checks_syntax_end_of_file_and_whole_set_limits() {
        for invalid in [
            "",
            "01",
            "0",
            "-1",
            "3-2",
            "1-201",
            "1,2,3,4,5,6,7,8,9",
            "1,1",
            "2,1-4",
            "2-4,4-5",
            "1/2",
            "1-",
            "3,",
            "1, 2",
            "18446744073709551616",
        ] {
            assert!(Lines::parse(invalid, 16).is_err(), "{invalid}");
        }
        assert!(Lines::parse("1-200", 16).is_ok());
        assert!(Lines::parse("1,2,3,4,5,6,7,8", 16).is_ok());
        assert_eq!(collect(&[""], "1", 4).unwrap().value[0]["text"], "");
        for parts in [vec![""], vec!["a"], vec!["a\n"], vec!["a", "\n"]] {
            assert!(collect(&parts, "1-2", 16).is_err());
            assert!(collect(&parts, "2,1", 16).is_err());
        }
        assert_eq!(
            collect(&["\n", "\n"], "2", 4).unwrap().value[0]["offset"],
            1
        );
    }
}
