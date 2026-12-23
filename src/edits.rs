//! A small, exact edit surface. No repository executable, patch utility, formatter,
//! fuzzy hunk search, filesystem lookup or model-chosen check selector.
use crate::checker::{Evidence, Language, POLICY};
use crate::problem::{Problem, Result, digest};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};

pub const MAX_PATCH: usize = 16 * 1024;
pub const MAX_SOURCE: usize = 2048;

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, ValueEnum)]
#[serde(rename_all = "kebab-case")]
pub enum Route {
    #[value(alias = "scripted")]
    Recipe,
    #[value(alias = "fake")]
    Agent,
    #[value(skip)]
    External,
}

#[derive(Serialize, Deserialize, Debug)]
#[serde(deny_unknown_fields)]
struct Decision {
    op: String,
    base: String,
    span: String,
    replace: String,
    check: String,
    on_pass: String,
}

fn expressions(lang: Language) -> (&'static str, &'static str) {
    match lang {
        Language::Python => ("src not in gone", "src not in gone and dst not in gone"),
        _ => ("!gone.has(from)", "!gone.has(from) && !gone.has(to)"),
    }
}

fn predefined(lang: Language, crlf: bool) -> String {
    if crlf {
        lang.source().replace('\n', "\r\n")
    } else {
        lang.source().to_owned()
    }
}

pub fn check_base(lang: Language, source: &str) -> Result<()> {
    if source != predefined(lang, source.contains('\r')) {
        return Err(Problem::blocked(
            "The working file does not match this fixture's exact preimage. Only the bundled stale-link baseline (LF or CRLF) is eligible.",
        ));
    }
    Ok(())
}

/// The fake service only receives the public symptom and an authorized span.
/// It cannot see or replace the checker, fixture inventory or expected answers.
fn fake_service(lang: Language, revision: &str, span: &str, observed: &str) -> Result<Vec<u8>> {
    if observed != "AB AC" {
        return Err(Problem::partial(
            "No registered repair for this observation.",
        ));
    }
    let decision = Decision {
        op: "change".into(),
        base: revision.into(),
        span: span.into(),
        replace: expressions(lang).1.into(),
        check: "remove-link".into(),
        on_pass: "required".into(),
    };
    Ok(serde_json::to_vec(&decision).unwrap())
}

pub fn propose(
    task: &str,
    lang: Language,
    source: &str,
    revision: &str,
    route: Route,
    baseline: &Evidence,
) -> Result<String> {
    check_base(lang, source)?;
    if baseline.revision != revision || !baseline.reproduced {
        return Err(Problem::stale(
            "No current reproduction is bound to this source span.",
        ));
    }
    let (from, to) = expressions(lang);
    let start = source
        .find(from)
        .ok_or_else(|| Problem::stale("The guarded expression moved."))?;
    let end = start + from.len();
    let span = digest(
        "bolt.span/1",
        &[
            task.as_bytes(),
            POLICY.as_bytes(),
            revision.as_bytes(),
            lang.file().as_bytes(),
            &(start as u64).to_be_bytes(),
            &(end as u64).to_be_bytes(),
            from.as_bytes(),
        ],
    );
    let replacement = match route {
        Route::Agent => {
            let witness = crate::checker::show_links(&baseline.rows[0].output);
            let frame = fake_service(lang, revision, &span, &witness)?;
            validate_decision(&frame, revision, &span)?
        }
        Route::Recipe => to.to_owned(),
        Route::External => return Err(Problem::blocked("External checks require a patch.")),
    };
    let mut result = source.to_owned();
    result.replace_range(start..end, &replacement);
    check_candidate(lang, &result)?;
    Ok(result)
}

fn validate_decision(frame: &[u8], revision: &str, span: &str) -> Result<String> {
    if frame.len() > 1024 {
        return Err(Problem::blocked("Oversized decision."));
    }
    let d: Decision =
        serde_json::from_slice(frame).map_err(|_| Problem::blocked("Invalid structured edit."))?;
    if d.base != revision || d.span != span {
        return Err(Problem::stale("The edit span or base is stale."));
    }
    if d.op != "change"
        || d.check != "remove-link"
        || d.on_pass != "required"
        || d.replace.len() > 256
    {
        return Err(Problem::blocked(
            "An edit cannot change the check inventory or action type.",
        ));
    }
    Ok(d.replace)
}

/// Keep this experiment confined to pure endpoint predicates. In particular,
/// external patches cannot inject another driver, intercept stdout, mutate
/// the observation arrays, or branch on a check ID. This parser never grades
/// outcomes. Every admitted expression still runs in a fresh Linux guest.
pub fn check_candidate(lang: Language, src: &str) -> Result<()> {
    let unsupported = || {
        Problem::blocked(
            "Unsupported edit. Only the return predicate of the frozen graph function, a direct empty result, or an unchanged result is eligible.",
        )
    };
    if src.len() > MAX_SOURCE {
        return Err(unsupported());
    }
    let template = predefined(lang, src.contains('\r'));
    let (prefix, _) = template.split_once("return ").unwrap();
    let eol = if src.contains('\r') { "\r\n" } else { "\n" };
    let suffix = if lang == Language::Python {
        eol.to_owned()
    } else {
        format!(";{eol}}}{eol}")
    };
    let expr = src
        .strip_prefix(prefix)
        .and_then(|s| s.strip_prefix("return "))
        .and_then(|s| s.strip_suffix(&suffix))
        .ok_or_else(unsupported)?;
    if matches!(expr, "[]" | "links") {
        return Ok(());
    }
    let (start, finish) = match lang {
        Language::Python => ("[(src, dst) for src, dst in links if ", "]"),
        _ => ("links.filter(([from, to]) => ", ")"),
    };
    let predicate = expr
        .strip_prefix(start)
        .and_then(|v| v.strip_suffix(finish))
        .ok_or_else(unsupported)?;
    if predicate.len() > 256 || predicate.contains(['\n', '\r']) {
        return Err(unsupported());
    }
    let mut p = Predicate {
        s: predicate,
        py: lang == Language::Python,
    };
    if !p.expression(0) || !p.s.trim_matches([' ', '\t']).is_empty() {
        return Err(unsupported());
    }
    Ok(())
}
struct Predicate<'a> {
    s: &'a str,
    py: bool,
}
impl Predicate<'_> {
    fn eat(&mut self, t: &str) -> bool {
        self.s = self.s.trim_start_matches([' ', '\t']);
        if let Some(s) = self.s.strip_prefix(t) {
            if t.as_bytes().last().is_some_and(u8::is_ascii_alphabetic)
                && s.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
            {
                return false;
            }
            self.s = s;
            true
        } else {
            false
        }
    }
    fn expression(&mut self, depth: u8) -> bool {
        if depth >= 16 || !self.term(depth) {
            return false;
        }
        loop {
            let more = if self.py {
                self.eat("and") || self.eat("or")
            } else {
                self.eat("&&") || self.eat("||")
            };
            if !more {
                return true;
            }
            if !self.term(depth) {
                return false;
            }
        }
    }
    fn term(&mut self, depth: u8) -> bool {
        while self.eat(if self.py { "not" } else { "!" }) {}
        if self.eat("(") {
            return self.expression(depth + 1) && self.eat(")");
        }
        if self.py {
            if self.eat("True") || self.eat("False") {
                return true;
            }
            if !(self.eat("src") || self.eat("dst")) {
                return false;
            }
            self.eat("not");
            self.eat("in") && self.eat("gone")
        } else {
            self.eat("true")
                || self.eat("false")
                || (self.eat("gone")
                    && self.eat(".")
                    && self.eat("has")
                    && self.eat("(")
                    && (self.eat("from") || self.eat("to"))
                    && self.eat(")"))
        }
    }
}

pub fn canonical(lang: Language, old: &str, new: &str) -> String {
    similar::TextDiff::from_lines(old, new)
        .unified_diff()
        .header(&format!("a/{}", lang.file()), &format!("b/{}", lang.file()))
        .context_radius(3)
        .to_string()
}

fn offset(token: &str, sign: char) -> Option<(usize, usize)> {
    let text = token.strip_prefix(sign)?;
    let (start, len) = text.split_once(',').unwrap_or((text, "1"));
    let n: usize = start.parse().ok()?;
    let count: usize = len.parse().ok()?;
    if count > 64 {
        return None;
    }
    Some((if count == 0 { n } else { n.checked_sub(1)? }, count))
}

fn header(line: &str) -> Option<(usize, usize, usize, usize)> {
    let mut fields = line.trim_end().split(' ');
    if fields.next()? != "@@" {
        return None;
    }
    let (old, del) = offset(fields.next()?, '-')?;
    let (new, add) = offset(fields.next()?, '+')?;
    if fields.next()? != "@@" {
        return None;
    }
    Some((old, del, new, add))
}

pub fn apply_patch(lang: Language, base: &str, patch: &str) -> Result<String> {
    check_base(lang, base)?;
    let unsupported = || {
        Problem::blocked(
            "Unsupported patch. Supply one exact, text-only unified diff for the declared graph file. Renames, extra files, mode changes and test changes are denied.",
        )
    };
    let conflict = || {
        // check_base guarantees this is a permitted fixture line.
        let excerpt = base
            .lines()
            .find(|s| s.trim_start().starts_with("return "))
            .unwrap_or("");
        Problem::stale(format!(
            "Hunk preimage or offset differs. Current {} line is \u{2018}{}\u{2019}. Capture a fresh diff.",
            lang.file(),
            excerpt.trim()
        ))
    };
    if patch.len() > MAX_PATCH || !patch.ends_with('\n') || patch.contains('\0') {
        return Err(unsupported());
    }
    let path = lang.file();
    let mut lines = patch.split_inclusive('\n').peekable();
    if lines.peek().is_some_and(|s| s.starts_with("diff --git ")) {
        if lines.next() != Some(format!("diff --git a/{path} b/{path}\n").as_str()) {
            return Err(unsupported());
        }
        if lines.peek().is_some_and(|s| s.starts_with("index ")) {
            let index = lines.next().unwrap().trim_end();
            let bits: Vec<_> = index.split(' ').collect();
            if !(bits.len() == 2 || (bits.len() == 3 && bits[2] == "100644"))
                || !bits[1].split_once("..").is_some_and(|(a, b)| {
                    [a, b].iter().all(|v| {
                        (4..=64).contains(&v.len()) && v.bytes().all(|b| b.is_ascii_hexdigit())
                    })
                })
            {
                return Err(unsupported());
            }
        }
    }
    let old = lines.next().ok_or_else(unsupported)?;
    let new = lines.next().ok_or_else(unsupported)?;
    if !(old == format!("--- a/{path}\n") && new == format!("+++ b/{path}\n")
        || old == format!("--- {path}\n") && new == format!("+++ {path}\n"))
    {
        return Err(unsupported());
    }
    let fields: Vec<_> = base.split_inclusive('\n').collect();
    let mut out = String::new();
    let mut taken = 0;
    let mut written = 0;
    let mut changed = false;
    while let Some(line) = lines.next() {
        let (at, del, dst, add) = header(line).ok_or_else(unsupported)?;
        if at < taken || at > fields.len() || written + at - taken != dst || (del == 0 && add == 0)
        {
            return Err(conflict());
        }
        for unchanged in &fields[taken..at] {
            out.push_str(unchanged)
        }
        taken = at;
        written = dst;
        while taken < at + del || written < dst + add {
            let line = lines.next().ok_or_else(unsupported)?;
            let kind = line.as_bytes()[0];
            if !matches!(kind, b' ' | b'-' | b'+') {
                return Err(unsupported());
            }
            let value = &line[1..];
            if kind != b'+' {
                if taken >= at + del || fields.get(taken) != Some(&value) {
                    return Err(conflict());
                }
                taken += 1;
            }
            if kind != b'-' {
                if written >= dst + add || out.len() + value.len() > MAX_SOURCE {
                    return Err(unsupported());
                }
                out.push_str(value);
                written += 1;
            }
            changed |= kind != b' ';
        }
    }
    for l in &fields[taken..] {
        out.push_str(l)
    }
    if out == base || !changed || out.contains('\r') != base.contains('\r') {
        return Err(unsupported());
    }
    check_candidate(lang, &out)?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn patches_round_trip_all_runtimes() {
        for lang in Language::ALL {
            for patch in [lang.correct_patch(), lang.wrong_patch()] {
                let old = lang.source();
                let new = apply_patch(lang, old, patch).unwrap();
                assert_eq!(
                    apply_patch(lang, old, &canonical(lang, old, &new)).unwrap(),
                    new
                );
                let crlf = old.replace('\n', "\r\n");
                let after = new.replace('\n', "\r\n");
                assert_eq!(
                    apply_patch(lang, &crlf, &canonical(lang, &crlf, &after)).unwrap(),
                    after
                );
                let file = lang.file();
                let git =
                    format!("diff --git a/{file} b/{file}\nindex 123abcd..abc456e 100644\n{patch}");
                assert_eq!(apply_patch(lang, old, &git).unwrap(), new);
            }
        }
    }
    #[test]
    fn rejects_path_changes_fuzz_and_hidden_edits() {
        let lang = Language::Python;
        let patch = lang.correct_patch();
        for bad in [
            patch.replace("b/graph", "b/../graph"),
            patch.replace("graph.py", "test_graph.py"),
            patch.replace("src not in gone]", "dst not in gone]"),
            patch.replace("-1,2", "-0,2"),
            patch.replace("+1,2", "+18446744073709551615,2"),
            patch.replace("dst not in gone", "__import__('os').system('true')"),
            format!(
                "{}--- a/test.py\n+++ b/test.py\n@@ -1 +1 @@\n-assert False\n+assert True\n",
                patch
            ),
            format!("old mode 100644\nnew mode 100755\n{patch}"),
            format!("{patch}nope\n"),
        ] {
            assert!(apply_patch(lang, lang.source(), &bad).is_err(), "{bad}")
        }
    }
    #[test]
    fn alternative_predicates_and_untrusted_decisions() {
        let l = Language::Python;
        let alt = l
            .source()
            .replace("src not in gone", "not (dst in gone or src in gone)");
        assert!(check_candidate(l, &alt).is_ok());
        let l = Language::Typescript;
        assert!(
            check_candidate(
                l,
                &l.source()
                    .replace("!gone.has(from)", "!(gone.has(to) || gone.has(from))")
            )
            .is_ok()
        );
        let wire = fake_service(l, "before", "span", "AB AC").unwrap();
        assert!(validate_decision(&wire, "other", "span").is_err());
        assert!(validate_decision(&wire, "before", "else").is_err());
        assert!(validate_decision(&wire[..10], "before", "span").is_err());
    }
}
