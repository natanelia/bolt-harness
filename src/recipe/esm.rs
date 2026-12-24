//! Static ECMAScript imports. Never resolve packages on the host.
//! Reject syntax that would require guessing lexical or parser state.
use super::{Hit, Matches, Rule};

pub(super) fn valid(name: &str) -> bool {
    let scoped = name.starts_with('@');
    let name = name.strip_prefix('@').unwrap_or(name);
    (!scoped || name.contains('/'))
        && name.split('/').all(|s| {
            s.as_bytes()
                .first()
                .is_some_and(|b| b.is_ascii_alphanumeric() || *b == b'_')
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'.'))
        })
}

fn initial(b: u8) -> bool {
    b.is_ascii_alphabetic() || matches!(b, b'_' | b'$')
}
fn word(s: &str) -> bool {
    s.as_bytes().first().is_some_and(|b| initial(*b))
}
fn quoted(s: &str) -> Option<&str> {
    matches!(s.as_bytes().first(), Some(b'\'' | b'"')).then(|| &s[1..s.len() - 1])
}

#[derive(Default)]
struct Lexer {
    block: bool,
    template: bool,
    nesting: usize,
}
impl Lexer {
    fn tokens<'a>(&mut self, line: &'a str, output: &mut Vec<&'a str>) -> Result<(), &'static str> {
        let data = line.as_bytes();
        let mut i = 0;
        output.clear();
        while i < data.len() {
            if self.block {
                if !data[i..].starts_with(b"*/") {
                    i += 1;
                    continue;
                }
                self.block = false;
                i += 2;
                continue;
            }
            if self.template {
                match data[i] {
                    b'\\' => i += 2,
                    b'$' if data[i..].starts_with(b"${") => return Err("template substitution"),
                    b'`' => {
                        self.template = false;
                        i += 1;
                    }
                    _ => i += 1,
                }
                continue;
            }
            if data[i..].starts_with(b"//") {
                break;
            }
            if data[i..].starts_with(b"/*") {
                self.block = true;
                i += 2;
                continue;
            }
            let start = i;
            let c = data[i];
            i += 1;
            match c {
                b' ' | b'\t' => continue,
                b'\'' | b'"' => loop {
                    if i >= data.len() {
                        return Err("continued string");
                    }
                    match data[i] {
                        b'\\' => i += 2,
                        b if b == c => {
                            i += 1;
                            break;
                        }
                        _ => i += 1,
                    }
                },
                b'`' => self.template = true,
                b'/' => return Err("ambiguous slash or regular expression"),
                b'(' | b'[' | b'{' => self.nesting += 1,
                b')' | b']' | b'}' => {
                    self.nesting = self.nesting.checked_sub(1).ok_or("unbalanced delimiters")?
                }
                b'\\' | b'\r' | 128..=255 => return Err("escaped or unsupported code token"),
                b if initial(b) => {
                    while i < data.len() && (initial(data[i]) || data[i].is_ascii_digit()) {
                        i += 1;
                    }
                }
                _ => (),
            }
            if output.len() == 512 {
                return Err("too many tokens in one line");
            }
            output.push(&line[start..i]);
        }
        Ok(())
    }
}

// Default, namespace, named imports, and their TypeScript type variants.
fn bindings(mut t: &[&str]) -> bool {
    if t.first() == Some(&"type") && t.len() > 1 && t[1] != "," {
        t = &t[1..];
    }
    if let [first, rest @ ..] = t
        && word(first)
    {
        if rest.is_empty() {
            return true;
        }
        let Some(next) = rest.strip_prefix(&[","]) else {
            return false;
        };
        t = next;
    }
    if let ["*", "as", name] = t {
        return word(name);
    }
    let ["{", members @ .., "}"] = t else {
        return false;
    };
    let members = members.strip_suffix(&[","]).unwrap_or(members);
    !members.is_empty()
        && members.split(|s| *s == ",").all(|part| match part {
            [a] | ["type", a] => word(a),
            [a, "as", b] | ["type", a, "as", b] => word(a) && word(b),
            _ => false,
        })
}
fn specifier<'a>(t: &[&'a str]) -> Option<&'a str> {
    let t = t.strip_suffix(&[";"]).unwrap_or(t);
    let rest = t.strip_prefix(&["import"])?;
    match rest {
        [literal] if quoted(literal).is_some() => Some(literal),
        [clause @ .., "from", literal] if quoted(literal).is_some() && bindings(clause) => {
            Some(literal)
        }
        _ => None,
    }
}

pub(super) fn scan(text: &str, rule: &Rule) -> Result<Matches, &'static str> {
    if text.contains(['\u{2028}', '\u{2029}']) {
        return Err("nonstandard line separator");
    }
    let mut lex = Lexer::default();
    let mut result = Matches::default();
    let mut target = false;
    let mut tokens = Vec::new();
    let mut start = 0;
    for (index, raw) in text.split_inclusive('\n').enumerate() {
        let line = raw
            .strip_suffix("\r\n")
            .or_else(|| raw.strip_suffix('\n'))
            .unwrap_or(raw);
        let offset = start;
        start += raw.len();
        let top = lex.nesting == 0 && !lex.template;
        lex.tokens(line, &mut tokens)?;
        if tokens.is_empty() {
            continue;
        }
        if tokens[0] == "import" && !matches!(tokens.get(1), Some(&"." | &"(")) {
            let token = specifier(&tokens).ok_or("unsupported or multiline static import")?;
            let name = quoted(token).ok_or("invalid module token")?;
            if name == rule.new {
                target = true;
            }
            if name == rule.old {
                if !top {
                    return Err("nested import");
                }
                // Both byte slices come from this exact line. A quoted
                // example in a preceding comment must not win a text search.
                let at = offset + (token.as_ptr() as usize - line.as_ptr() as usize) + 1;
                result.push(Hit {
                    at,
                    line: index + 1,
                })?;
            }
            continue;
        }
        if tokens.iter().any(|v| quoted(v) == Some(rule.old.as_str()))
            && (tokens
                .iter()
                .any(|v| matches!(*v, "import" | "from" | "require" | "export"))
                || !top)
        {
            return Err("dynamic, multiline, re-export or compound import");
        }
    }
    if lex.block || lex.template || lex.nesting != 0 {
        return Err("unclosed comment, template or delimiter");
    }
    if target && !result.hits.is_empty() {
        return Err("destination already imported");
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn rule() -> Rule {
        Rule {
            language: crate::recipe::Language::Esm,
            old: "@app/old".into(),
            new: "@app/new".into(),
        }
    }
    #[test]
    fn only_live_specifiers_move() {
        let text = "/* import '@app/old'; */ import type { ABC as A } from '@app/old';\nconst doc = `\nimport '@app/old';\n`;\n// import '@app/old';\nimport X, * as all from \"@app/old\";\nimport {type B, C as D, E,} from '@app/old'\nimport '@app/old';\nconst x = 'import \"@app/old\"';\n";
        let hits = scan(text, &rule()).unwrap().hits;
        assert_eq!(
            hits.iter().map(|h| h.line).collect::<Vec<_>>(),
            vec![1, 6, 7, 8]
        );
        assert_eq!(
            hits[0].at,
            text.lines().next().unwrap().rfind("@app/old").unwrap()
        );
        for hit in hits {
            assert!(text[hit.at..].starts_with("@app/old"));
        }
    }
    #[test]
    fn uncertain_imports_require_review() {
        for source in [
            "export {A} from '@app/old'",
            "import('@app/old')",
            "const x=require('@app/old')",
            "import {\n X\n} from '@app/old'",
            "import '@app/old'; import 'a'",
            "import '@app/old' with {type:'json'}",
            "const y = `${1}`",
            "const exp = /abc/",
            "import '@app/new';",
        ] {
            assert!(
                scan(&format!("import '@app/old'\n{source}"), &rule()).is_err(),
                "{source}"
            );
        }
        for path in [
            "./lib",
            "../lib",
            "@bad",
            "@a/../b",
            "https://evil.invalid",
            "foo//bar",
            "",
            "@/a",
        ] {
            assert!(!valid(path));
        }
    }
}
