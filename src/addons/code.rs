//! A data-only Code Mode. Compile every branch first. The only possible
//! external call is the host-supplied, separately authorized callback.
mod parser;
#[cfg(test)]
mod tests;

use crate::problem::{Problem, Result};
use nymcode_core::safe_text;
use serde_json::Value;

pub(super) const MAX_PROGRAM: usize = 8 * 1024;
const MAX_OPS: usize = 512;
const MAX_DEPTH: usize = 24;
const MAX_CALLS: usize = 8;
const MAX_VALUE: usize = 64 * 1024;
const MAX_ITEMS: usize = 2048;
const MAX_OUTPUT: usize = 12 * 1024;
const SAFE_INTEGER: u64 = (1 << 53) - 1;

fn limit() -> Problem {
    Problem::exhausted("Code Mode exceeds its operation, call, depth or value budget.")
}

fn invalid() -> Problem {
    Problem::blocked(
        "Unsupported Code Mode syntax. Use const, if, return and await tools.name({...}).",
    )
}

fn mismatch() -> Problem {
    Problem::blocked("Code Mode expected a matching JSON value, property or array index.")
}

fn key(name: &str) -> Result<()> {
    if matches!(name, "__proto__" | "prototype" | "constructor") {
        return Err(Problem::blocked("Code Mode forbids prototype access."));
    }
    Ok(())
}

enum Jump {
    Always,
    IfFalse,
    And,
    Or,
}

// Only the parser creates instructions. It resolves locals and patches forward
// jumps, including for lazy operators. There are no indirect calls or loops.
enum Op<'a> {
    Literal(Value),
    Input,
    Load(usize),
    Store(usize),
    Field(String),
    Index(usize),
    Array(usize),
    Object(Vec<String>),
    Not,
    Compare(&'a str),
    Branch(Jump, usize),
    Call(&'a str),
    Return,
}

pub(super) fn validate(program: &str) -> Result<()> {
    parser::compile(program).map(drop)
}

// A pack can call only workspace primitives. Preview and dispatch use
// the same set. Freeform programs can also call host-selected tools.
pub(super) fn pack_primitive(name: &str) -> bool {
    matches!(name, "read" | "search" | "workspace" | "checks")
}

pub(super) fn validate_pack(program: &str, position: usize) -> Result<()> {
    // Inspect the resolved operations, including branches skipped for a
    // particular input. Never echo strings, variable names or program text.
    for op in parser::compile(program)? {
        if let Op::Call(name) = op
            && !pack_primitive(name)
        {
            return Err(Problem::blocked(format!(
                "Extension tool {position} cannot call tools.{name}. Use tools.search, tools.read, tools.workspace or tools.checks."
            )));
        }
    }
    Ok(())
}

// Charge copied values before cloning. Count container entries separately
// because compact JSON can describe many allocations. Check raw string sizes
// before walking them, and bound recursive descent before serialization.
struct Budget {
    bytes: usize,
    values: usize,
}

impl Budget {
    fn take(&mut self, n: usize) -> Result<()> {
        self.bytes = self.bytes.checked_sub(n).ok_or_else(limit)?;
        Ok(())
    }

    fn string(&mut self, text: &str) -> Result<()> {
        self.take(2 + text.len())?;
        safe_text(text)?;
        // The screen rejects all other C0 controls. Each remaining escape
        // requires one additional byte in compact serde_json output.
        self.take(
            text.bytes()
                .filter(|b| matches!(b, b'"' | b'\\' | b'\r' | b'\n' | b'\t'))
                .count(),
        )
    }

    fn walk(&mut self, value: &Value, depth: usize) -> Result<()> {
        if depth > MAX_DEPTH {
            return Err(limit());
        }
        self.values = self.values.checked_sub(1).ok_or_else(limit)?;
        match value {
            Value::Null | Value::Bool(true) => self.take(4),
            Value::Bool(false) => self.take(5),
            Value::String(s) => self.string(s),
            Value::Number(n) => {
                if n.as_f64().is_none_or(|n| n.abs() > SAFE_INTEGER as f64) {
                    return Err(Problem::blocked("Use safe integers in Code Mode."));
                }
                self.take(n.to_string().len())
            }
            Value::Array(items) => {
                self.take(2 + items.len().saturating_sub(1))?;
                for item in items {
                    self.walk(item, depth + 1)?;
                }
                Ok(())
            }
            Value::Object(map) => {
                self.take(2 + map.len().saturating_sub(1) + map.len())?;
                for (name, child) in map {
                    self.string(name)?;
                    key(name)?;
                    self.walk(child, depth + 1)?;
                }
                Ok(())
            }
        }
    }

    fn charge(&mut self, value: &Value, cap: usize) -> Result<()> {
        let mut part = Self {
            bytes: cap,
            values: MAX_ITEMS,
        };
        part.walk(value, 1)?;
        self.take(cap - part.bytes)?;
        self.values = self
            .values
            .checked_sub(MAX_ITEMS - part.values)
            .ok_or_else(limit)?;
        Ok(())
    }

    fn copy(&mut self, value: &Value) -> Result<Value> {
        self.charge(value, MAX_VALUE)?;
        Ok(value.clone())
    }

    // The source has already passed a full value check. When a binding is
    // immediately projected, copy only the selected subtree. A large search
    // result can then supply several small fields without repeated clones.
    fn load(&mut self, mut value: &Value, ops: &[Op<'_>], pc: &mut usize) -> Result<Value> {
        loop {
            match (ops.get(*pc), value) {
                (Some(Op::Field(name)), Value::Object(map)) => {
                    value = map.get(name).ok_or_else(mismatch)?;
                }
                (Some(Op::Index(i)), Value::Array(items)) => {
                    value = items.get(*i).ok_or_else(mismatch)?;
                }
                (Some(Op::Field(name)), Value::Array(items)) if name == "length" => {
                    *pc += 1;
                    return Ok(Value::from(items.len()));
                }
                (Some(Op::Field(name)), Value::String(s)) if name == "length" => {
                    *pc += 1;
                    return Ok(Value::from(s.encode_utf16().count()));
                }
                (Some(Op::Index(_) | Op::Field(_)), _) => return Err(mismatch()),
                _ => return self.copy(value),
            }
            *pc += 1;
        }
    }
}

fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() != Some(0.0),
        Value::String(s) => !s.is_empty(),
        Value::Object(_) | Value::Array(_) => true,
    }
}

fn compare(op: &str, a: &Value, b: &Value) -> Result<bool> {
    if matches!(op, "===" | "!==") {
        let equal = match (a, b) {
            (Value::Number(x), Value::Number(y)) => x.as_f64() == y.as_f64(),
            // JSON copies have no JavaScript reference identity.
            (Value::Object(_) | Value::Array(_), Value::Object(_) | Value::Array(_)) => {
                return Err(mismatch());
            }
            _ => a == b,
        };
        return Ok(equal == (op == "==="));
    }
    let x = a.as_f64().ok_or_else(mismatch)?;
    let y = b.as_f64().ok_or_else(mismatch)?;
    match op {
        "<" => Ok(x < y),
        "<=" => Ok(x <= y),
        ">" => Ok(x > y),
        ">=" => Ok(x >= y),
        _ => Err(invalid()),
    }
}

pub(super) fn execute(
    program: &str,
    input: &Value,
    mut invoke: impl FnMut(&str, Value) -> Result<Value>,
) -> Result<Value> {
    let ops = parser::compile(program)?;
    let mut budget = Budget {
        bytes: 512 * 1024,
        values: 8192,
    };
    budget.charge(input, MAX_VALUE)?;
    let mut stack = Vec::<Value>::new();
    let mut locals = Vec::<Value>::new();
    let mut pc = 0;
    let mut calls = 0;
    while let Some(op) = ops.get(pc) {
        pc += 1;
        let value = match op {
            Op::Literal(v) => budget.copy(v)?,
            Op::Input => budget.load(input, &ops, &mut pc)?,
            Op::Load(i) => budget.load(locals.get(*i).ok_or_else(invalid)?, &ops, &mut pc)?,
            Op::Store(i) => {
                // Slots are lexical. Drop obsolete branch-local values when
                // the enclosing block reuses their positions.
                locals.truncate(*i);
                locals.push(stack.pop().ok_or_else(invalid)?);
                continue;
            }
            Op::Field(name) => match stack.pop() {
                Some(Value::Object(mut obj)) => obj.remove(name).ok_or_else(mismatch)?,
                Some(Value::Array(items)) if name == "length" => Value::from(items.len()),
                Some(Value::String(s)) if name == "length" => Value::from(s.encode_utf16().count()),
                _ => return Err(mismatch()),
            },
            Op::Index(i) => match stack.pop() {
                Some(Value::Array(mut items)) if *i < items.len() => items.swap_remove(*i),
                _ => return Err(mismatch()),
            },
            Op::Array(n) => {
                let from = stack.len().checked_sub(*n).ok_or_else(invalid)?;
                let array = Value::Array(stack.split_off(from));
                budget.charge(&array, MAX_VALUE)?;
                array
            }
            Op::Object(keys) => {
                let from = stack.len().checked_sub(keys.len()).ok_or_else(invalid)?;
                let object = Value::Object(keys.iter().cloned().zip(stack.drain(from..)).collect());
                budget.charge(&object, MAX_VALUE)?;
                object
            }
            Op::Not => Value::Bool(!truthy(&stack.pop().ok_or_else(invalid)?)),
            Op::Compare(op) => {
                let b = stack.pop().ok_or_else(invalid)?;
                let a = stack.pop().ok_or_else(invalid)?;
                Value::Bool(compare(op, &a, &b)?)
            }
            Op::Branch(test, target) => {
                let jump = match test {
                    Jump::Always => true,
                    Jump::IfFalse => !truthy(&stack.pop().ok_or_else(invalid)?),
                    Jump::And | Jump::Or => {
                        let skip =
                            truthy(stack.last().ok_or_else(invalid)?) == matches!(test, Jump::Or);
                        if !skip {
                            stack.pop();
                        }
                        skip
                    }
                };
                if jump {
                    if *target < pc || *target > ops.len() {
                        return Err(invalid());
                    }
                    pc = *target;
                }
                continue;
            }
            Op::Call(name) => {
                calls += 1;
                if calls > MAX_CALLS {
                    return Err(limit());
                }
                let args = stack.pop().filter(Value::is_object).ok_or_else(mismatch)?;
                let reply = invoke(name, args)?;
                budget.charge(&reply, MAX_VALUE)?;
                reply
            }
            Op::Return => {
                let result = stack.pop().ok_or_else(invalid)?;
                if !stack.is_empty() {
                    return Err(invalid());
                }
                budget.charge(&result, MAX_OUTPUT)?;
                return Ok(result);
            }
        };
        stack.push(value);
    }
    Err(invalid())
}
