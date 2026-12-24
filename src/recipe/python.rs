//! A deliberately small Python source language. Only the module token in
//! a top-level, single-line absolute "from" statement can be replaced.
//! Reject lexical ambiguity instead of guessing Python semantics.
use super::{Hit, Matches, Rule};

fn identifier(name: &str) -> bool {
    name.as_bytes()
        .first()
        .is_some_and(|c| *c == b'_' || c.is_ascii_alphabetic())
        && name.bytes().all(|c| c == b'_' || c.is_ascii_alphanumeric())
        && !matches!(
            name,
            "False"
                | "None"
                | "True"
                | "and"
                | "as"
                | "assert"
                | "async"
                | "await"
                | "break"
                | "class"
                | "continue"
                | "def"
                | "del"
                | "elif"
                | "else"
                | "except"
                | "finally"
                | "for"
                | "from"
                | "global"
                | "if"
                | "import"
                | "in"
                | "is"
                | "lambda"
                | "nonlocal"
                | "not"
                | "or"
                | "pass"
                | "raise"
                | "return"
                | "try"
                | "while"
                | "with"
                | "yield"
        )
}
pub(super) fn valid(name: &str) -> bool {
    !name.starts_with("__future__") && name.split('.').all(identifier)
}

fn names(list: &str) -> bool {
    list.split(',').all(|item| {
        let mut parts = item.split_ascii_whitespace();
        if !parts.next().is_some_and(identifier) {
            return false;
        }
        match parts.next() {
            None => true,
            Some("as") => parts.next().is_some_and(identifier) && parts.next().is_none(),
            _ => false,
        }
    })
}

// Blank quoted bytes and comments in place. Retain the exact offsets of
// code, including when a comment or docstring contains multibyte text.
#[derive(Default)]
struct Lex {
    triple: Option<u8>,
    nesting: usize,
}
impl Lex {
    fn mask(&mut self, code: &mut [u8]) -> Result<(), &'static str> {
        let mut i = 0;
        let mut single = None;
        while i < code.len() {
            let c = code[i];
            if let Some(q) = self.triple.or(single) {
                if c == b'\\' {
                    if i + 1 == code.len() {
                        return Err("continued string");
                    }
                    code[i..i + 2].fill(b' ');
                    i += 2;
                } else if c == q && self.triple.is_some() && code[i..].starts_with(&[q; 3]) {
                    code[i..i + 3].fill(b' ');
                    self.triple = None;
                    i += 3;
                } else {
                    if c == q {
                        single = None;
                    }
                    code[i] = b' ';
                    i += 1;
                }
                continue;
            }
            match c {
                b'#' => {
                    code[i..].fill(b' ');
                    break;
                }
                b'\'' | b'"' => {
                    let prefix = code[..i]
                        .iter()
                        .rev()
                        .take_while(|v| v.is_ascii_alphabetic());
                    if prefix
                        .into_iter()
                        .any(|c| matches!(c.to_ascii_lowercase(), b'f' | b't'))
                    {
                        return Err("formatted string");
                    }
                    let len = if code[i..].starts_with(&[c; 3]) {
                        self.triple = Some(c);
                        3
                    } else {
                        single = Some(c);
                        1
                    };
                    code[i..i + len].fill(b' ');
                    // Preserve a fence so a string cannot join two tokens.
                    code[i] = b'!';
                    i += len;
                    continue;
                }
                b'(' | b'[' | b'{' => self.nesting += 1,
                b')' | b']' | b'}' => {
                    self.nesting = self.nesting.checked_sub(1).ok_or("unbalanced delimiters")?
                }
                b'\\' => return Err("explicit continuation"),
                b'\r' | 0x0c => return Err("unusual line break"),
                128..=255 => return Err("non-ASCII identifier"),
                _ => (),
            }
            i += 1;
        }
        if single.is_some() {
            return Err("unterminated string");
        }
        Ok(())
    }
}

pub(super) fn scan(text: &str, rule: &Rule) -> Result<Matches, &'static str> {
    let mut lex = Lex::default();
    let mut offset = 0;
    let mut matches = Matches::default();
    let mut target = false;
    for (index, raw) in text.split_inclusive('\n').enumerate() {
        let line = raw
            .strip_suffix("\r\n")
            .or_else(|| raw.strip_suffix('\n'))
            .unwrap_or(raw);
        let start = offset;
        offset += raw.len();
        if index < 2
            && line.trim_start().starts_with('#')
            && (line.contains("coding:") || line.contains("coding="))
            && !line.to_ascii_lowercase().contains("utf-8")
        {
            return Err("source encoding");
        }
        let top = lex.nesting == 0 && lex.triple.is_none();
        let mut bytes = line.as_bytes().to_vec();
        lex.mask(&mut bytes)?;
        let code = std::str::from_utf8(&bytes).map_err(|_| "source encoding")?;
        if !code.contains("import") {
            continue;
        }
        let normal = code.trim_start();
        let Some(rest) = normal
            .strip_prefix("from")
            .filter(|x| x.starts_with([' ', '\t']))
        else {
            if code.contains(&rule.old)
                && (normal.starts_with("import ")
                    || normal.starts_with("import\t")
                    || code.contains(';')
                    || code.contains(':'))
            {
                return Err("plain or compound import");
            }
            continue;
        };
        let module = rest.trim_start();
        let end = module.find(char::is_whitespace).unwrap_or(module.len());
        let name = &module[..end];
        if name == rule.new {
            target = true;
        }
        if name != rule.old {
            if code.contains(';') && code.contains(&rule.old) {
                return Err("compound statement");
            }
            if module.contains(&rule.old) && !valid(name) {
                return Err("relative or spaced module");
            }
            continue;
        }
        if !top || code != normal {
            return Err("nested import");
        }
        let items = module[end..]
            .trim_start()
            .strip_prefix("import")
            .filter(|x| x.starts_with([' ', '\t']))
            .ok_or("unsupported import syntax")?;
        if !names(items) {
            return Err("multiline, wildcard or compound import");
        }
        matches.push(Hit {
            at: start + code.len() - module.len(),
            line: index + 1,
        })?;
    }
    if lex.triple.is_some() || lex.nesting != 0 {
        return Err("unclosed string or delimiter");
    }
    if target && !matches.hits.is_empty() {
        return Err("destination already imported");
    }
    Ok(matches)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn rule() -> Rule {
        Rule {
            language: crate::recipe::Language::Python,
            old: "pkg.old".into(),
            new: "pkg.next".into(),
        }
    }
    #[test]
    fn ignores_text_and_preserves_exact_byte_offsets() {
        let text = "# from pkg.old import A\ns='from pkg.old import B'\n\"\"\"🐍\nfrom pkg.old import C\n\"\"\"\nfrom pkg.old.other import D\nfrom\tpkg.old import E as Alt, F  # note\r\n";
        let hits = scan(text, &rule()).unwrap().hits;
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].line, 7);
        assert_eq!(hits[0].at, text.rfind("pkg.old").unwrap());
    }
    #[test]
    fn ambiguous_files_reject_the_whole_batch() {
        for tail in [
            "import pkg.old",
            "from pkg.old import *",
            "from pkg.old import (A)",
            "  from pkg.old import A",
            "from pkg.old import A; pass",
            "from pkg.next import C",
            "from .pkg.old import A",
            "name = f'{x}'",
            "x=\"\"\"",
            "import pkg.old as alias",
        ] {
            assert!(
                scan(&format!("from pkg.old import B\n{tail}"), &rule()).is_err(),
                "{tail}"
            );
        }
    }
}
