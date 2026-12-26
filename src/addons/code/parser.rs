//! Compile a restricted JS expression language. Resolve every binding, call
//! name and jump before the first tool invocation, including unchosen paths.
use super::{
    Jump, MAX_CALLS, MAX_DEPTH, MAX_OPS, MAX_PROGRAM, Op, SAFE_INTEGER, invalid, key, limit,
};
use crate::problem::{Problem, Result};
use bolt_core::safe_text;
use serde_json::Value;
use std::collections::BTreeSet;

// Disallow shadowing the two host values, strict-mode reserved words,
// and the undefined value, which cannot be represented by JSON.
const RESERVED: &[&str] = &[
    "input",
    "tools",
    "undefined",
    "arguments",
    "eval",
    "await",
    "break",
    "case",
    "catch",
    "class",
    "const",
    "continue",
    "debugger",
    "default",
    "delete",
    "do",
    "else",
    "enum",
    "export",
    "extends",
    "false",
    "finally",
    "for",
    "function",
    "if",
    "implements",
    "import",
    "in",
    "instanceof",
    "interface",
    "let",
    "new",
    "null",
    "package",
    "private",
    "protected",
    "public",
    "return",
    "static",
    "super",
    "switch",
    "this",
    "throw",
    "true",
    "try",
    "typeof",
    "var",
    "void",
    "while",
    "with",
    "yield",
];

fn identifier(s: &str) -> bool {
    s.as_bytes()
        .first()
        .is_some_and(|b| b.is_ascii_alphabetic() || matches!(b, b'_' | b'$'))
}

fn tokens(mut s: &str) -> Result<Vec<&str>> {
    let mut out = Vec::new();
    let mut newline = false;
    while !s.is_empty() {
        let rest = s.trim_start_matches([' ', '\r', '\n', '\t']);
        newline |= s[..s.len() - rest.len()].contains(['\r', '\n']);
        s = rest;
        if s.is_empty() {
            break;
        }
        if s.starts_with("//") {
            s = &s[s.find(['\r', '\n']).unwrap_or(s.len())..];
            continue;
        }
        if let Some(comment) = s.strip_prefix("/*") {
            let (text, rest) = comment.split_once("*/").ok_or_else(invalid)?;
            newline |= text.contains(['\r', '\n']);
            s = rest;
            continue;
        }
        if newline && out.last() == Some(&"return") {
            return Err(invalid());
        }
        newline = false;
        let first = s.as_bytes()[0];
        let size = if matches!(first, b'"' | b'\'') {
            let mut escaped = false;
            let end = s
                .bytes()
                .enumerate()
                .skip(1)
                .find(|&(_, b)| {
                    let done = !escaped && b == first;
                    escaped = !escaped && b == b'\\';
                    done
                })
                .ok_or_else(invalid)?
                .0
                + 1;
            if s[..end].contains(['\n', '\r']) {
                return Err(invalid());
            }
            end
        } else if identifier(s) {
            s.bytes()
                .take_while(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'$'))
                .count()
        } else if first.is_ascii_digit() {
            s.bytes().take_while(u8::is_ascii_digit).count()
        } else if let Some(op) = ["===", "!==", "&&", "||", "<=", ">="]
            .iter()
            .find(|op| s.starts_with(**op))
        {
            op.len()
        } else if b"(){}[].,;:?!<>=-".contains(&first) {
            1
        } else {
            return Err(invalid());
        };
        if out.len() >= 3 * MAX_OPS {
            return Err(limit());
        }
        out.push(&s[..size]);
        s = &s[size..];
    }
    Ok(out)
}

fn quoted(token: &str) -> Result<String> {
    let decoded = if token.starts_with('"') {
        serde_json::from_str::<String>(token).map_err(|_| invalid())?
    } else {
        let mut result = String::new();
        let mut chars = token[1..token.len() - 1].chars();
        while let Some(c) = chars.next() {
            result.push(if c == '\\' {
                chars
                    .next()
                    .filter(|c| matches!(c, '\'' | '\\'))
                    .ok_or_else(invalid)?
            } else {
                c
            });
        }
        result
    };
    safe_text(&decoded)?;
    Ok(decoded)
}

fn integer(raw: &str) -> Result<u64> {
    if raw.len() > 1 && raw.starts_with('0') {
        return Err(invalid());
    }
    raw.parse::<u64>()
        .ok()
        .filter(|n| *n <= SAFE_INTEGER)
        .ok_or_else(invalid)
}

struct Parser<'a> {
    words: Vec<&'a str>,
    pos: usize,
    locals: Vec<&'a str>,
    ops: Vec<Op<'a>>,
    calls: usize,
}

pub(super) fn compile(source: &str) -> Result<Vec<Op<'_>>> {
    if source.len() > MAX_PROGRAM {
        return Err(Problem::exhausted("Code Mode program exceeds 8 KiB."));
    }
    safe_text(source)?;
    let mut p = Parser {
        words: tokens(source)?,
        pos: 0,
        locals: vec![],
        ops: vec![],
        calls: 0,
    };
    if !p.block(0)? || !p.peek().is_empty() {
        return Err(Problem::blocked(
            "Code Mode requires an explicit return on every path.",
        ));
    }
    Ok(p.ops)
}

impl<'a> Parser<'a> {
    fn peek(&self) -> &'a str {
        self.words.get(self.pos).copied().unwrap_or("")
    }

    fn next(&mut self) -> Result<&'a str> {
        let word = self.words.get(self.pos).copied().ok_or_else(invalid)?;
        self.pos += 1;
        Ok(word)
    }

    fn eat(&mut self, word: &str) -> bool {
        if self.peek() == word {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    fn expect(&mut self, word: &str) -> Result<()> {
        if self.eat(word) {
            Ok(())
        } else {
            Err(invalid())
        }
    }

    fn emit(&mut self, op: Op<'a>) -> Result<()> {
        if self.ops.len() >= MAX_OPS {
            return Err(limit());
        }
        self.ops.push(op);
        Ok(())
    }

    fn jump(&mut self, test: Jump) -> Result<usize> {
        let here = self.ops.len();
        self.emit(Op::Branch(test, 0))?;
        Ok(here)
    }

    fn resolve(&mut self, at: usize) -> Result<()> {
        let next = self.ops.len();
        let Some(Op::Branch(_, to)) = self.ops.get_mut(at) else {
            return Err(invalid());
        };
        *to = next;
        Ok(())
    }

    fn block(&mut self, depth: usize) -> Result<bool> {
        let scope = self.locals.len();
        let mut returned = false;
        while !matches!(self.peek(), "" | "}") {
            if returned {
                return Err(Problem::blocked(
                    "Code Mode contains unreachable statements.",
                ));
            }
            returned = self.statement(depth)?;
        }
        self.locals.truncate(scope);
        Ok(returned)
    }

    fn arm(&mut self, depth: usize) -> Result<bool> {
        if self.eat("{") {
            let done = self.block(depth)?;
            self.expect("}")?;
            Ok(done)
        } else if matches!(self.peek(), "return" | "if") {
            self.statement(depth)
        } else {
            Err(invalid())
        }
    }

    fn statement(&mut self, depth: usize) -> Result<bool> {
        if depth >= MAX_DEPTH {
            return Err(limit());
        }
        if self.eat("if") {
            self.expect("(")?;
            self.expr(depth + 1, 0)?;
            self.expect(")")?;
            let no = self.jump(Jump::IfFalse)?;
            let yes_returns = self.arm(depth + 1)?;
            if !self.eat("else") {
                self.resolve(no)?;
                return Ok(false);
            }
            let end = self.jump(Jump::Always)?;
            self.resolve(no)?;
            let no_returns = self.arm(depth + 1)?;
            self.resolve(end)?;
            return Ok(yes_returns && no_returns);
        }
        let returns = self.eat("return");
        if returns {
            self.expr(depth + 1, 0)?;
            self.emit(Op::Return)?;
        } else {
            self.expect("const")?;
            let name = self.next()?;
            if !identifier(name) || self.locals.contains(&name) || RESERVED.contains(&name) {
                return Err(invalid());
            }
            key(name)?;
            self.expect("=")?;
            self.expr(depth + 1, 0)?;
            self.emit(Op::Store(self.locals.len()))?;
            self.locals.push(name);
        }
        if !self.eat(";") && !matches!(self.peek(), "}" | "") {
            return Err(invalid());
        }
        Ok(returns)
    }

    fn local(&mut self, word: &str) -> Result<()> {
        if word == "input" {
            return self.emit(Op::Input);
        }
        let i = self
            .locals
            .iter()
            .position(|&s| s == word)
            .ok_or_else(|| Problem::blocked("Unknown Code Mode binding."))?;
        self.emit(Op::Load(i))
    }

    fn object(&mut self, depth: usize) -> Result<()> {
        let mut names = Vec::new();
        let mut unique = BTreeSet::new();
        while !self.eat("}") {
            let raw = self.next()?;
            let name = if identifier(raw) {
                raw.to_owned()
            } else if raw.starts_with(['"', '\'']) {
                quoted(raw)?
            } else {
                return Err(invalid());
            };
            key(&name)?;
            if !unique.insert(name.clone()) {
                return Err(Problem::blocked("Repeated key in Code Mode object."));
            }
            names.push(name);
            if self.eat(":") {
                self.expr(depth, 0)?;
            } else {
                self.local(raw)?;
            }
            if !self.eat(",") {
                self.expect("}")?;
                break;
            }
        }
        self.emit(Op::Object(names))
    }

    fn tool(&mut self, depth: usize) -> Result<()> {
        self.expect("tools")?;
        self.expect(".")?;
        let name = self.next()?;
        if !matches!(
            name,
            "search" | "read" | "workspace" | "checks" | "extension" | "mcp"
        ) {
            return Err(Problem::blocked("Unknown Code Mode tool."));
        }
        self.calls += 1;
        if self.calls > MAX_CALLS {
            return Err(limit());
        }
        self.expect("(")?;
        self.expr(depth, 0)?;
        self.expect(")")?;
        if matches!(self.peek(), "." | "[") {
            return Err(Problem::blocked(
                "Assign or parenthesize the awaited result before selecting a field.",
            ));
        }
        self.emit(Op::Call(name))
    }

    fn atom(&mut self, depth: usize) -> Result<()> {
        match self.next()? {
            "(" => {
                self.expr(depth, 0)?;
                self.expect(")")
            }
            "!" => {
                self.expr(depth, 5)?;
                self.emit(Op::Not)
            }
            "await" => self.tool(depth),
            "{" => self.object(depth),
            "[" => {
                let mut n = 0;
                while !self.eat("]") {
                    self.expr(depth, 0)?;
                    n += 1;
                    if !self.eat(",") {
                        self.expect("]")?;
                        break;
                    }
                }
                self.emit(Op::Array(n))
            }
            "true" => self.emit(Op::Literal(Value::Bool(true))),
            "false" => self.emit(Op::Literal(Value::Bool(false))),
            "null" => self.emit(Op::Literal(Value::Null)),
            "-" => {
                let n = integer(self.next()?)?;
                self.emit(Op::Literal(Value::from(-(n as i64))))
            }
            raw if raw.starts_with(['"', '\'']) => {
                self.emit(Op::Literal(Value::String(quoted(raw)?)))
            }
            raw if identifier(raw) => self.local(raw),
            raw => self.emit(Op::Literal(Value::from(integer(raw)?))),
        }
    }

    fn expr(&mut self, depth: usize, min: u8) -> Result<()> {
        if depth > MAX_DEPTH {
            return Err(limit());
        }
        self.atom(depth + 1)?;
        loop {
            if self.eat(".") {
                let field = self.next()?;
                if !identifier(field) {
                    return Err(invalid());
                }
                key(field)?;
                self.emit(Op::Field(field.to_owned()))?;
            } else if self.eat("[") {
                let raw = self.next()?;
                self.expect("]")?;
                if raw.starts_with(['"', '\'']) {
                    let field = quoted(raw)?;
                    key(&field)?;
                    self.emit(Op::Field(field))?;
                } else {
                    let i = usize::try_from(integer(raw)?).map_err(|_| invalid())?;
                    self.emit(Op::Index(i))?;
                }
            } else {
                break;
            }
        }
        loop {
            let op = self.peek();
            let priority = match op {
                "||" => 1,
                "&&" => 2,
                "===" | "!==" => 3,
                "<" | ">" | "<=" | ">=" => 4,
                _ => break,
            };
            if priority < min {
                break;
            }
            self.next()?;
            if matches!(op, "&&" | "||") {
                let skip = self.jump(if op == "&&" { Jump::And } else { Jump::Or })?;
                self.expr(depth + 1, priority + 1)?;
                self.resolve(skip)?;
            } else {
                self.expr(depth + 1, priority + 1)?;
                self.emit(Op::Compare(op))?;
            }
        }
        if min == 0 && self.eat("?") {
            let no = self.jump(Jump::IfFalse)?;
            self.expr(depth + 1, 0)?;
            self.expect(":")?;
            let end = self.jump(Jump::Always)?;
            self.resolve(no)?;
            self.expr(depth + 1, 0)?;
            self.resolve(end)?;
        }
        Ok(())
    }
}
