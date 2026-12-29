//! Parse one explicitly selected Agent Skills document as advisory text.
//! The parser cannot open files, expand references or register tools.
use crate::problem::{Problem, Result};
use nymcode_core::safe_text;
use std::collections::BTreeSet;

pub(super) const MAX_BYTES: usize = 16 * 1024;
const HEADER_BYTES: usize = 4 * 1024;
type Lines<'a> = std::iter::Peekable<std::str::Lines<'a>>;

pub(super) struct Skill {
    pub name: String,
    pub description: String,
    pub body: String,
}

fn invalid() -> Problem {
    Problem::blocked(
        "Invalid or unsupported SKILL.md front matter. Use a name and description between --- lines.",
    )
}

fn sections(data: &str) -> Result<(&str, &str)> {
    let fence = |s: &str| matches!(s, "---\n" | "---\r\n");
    let mut lines = data.split_inclusive('\n');
    let first = lines.next().filter(|s| fence(s)).ok_or_else(invalid)?.len();
    let mut pos = first;
    for line in lines {
        if fence(line) {
            return Ok((&data[first..pos], &data[pos + line.len()..]));
        }
        pos += line.len();
        if pos - first > HEADER_BYTES {
            return Err(Problem::exhausted("SKILL.md front matter exceeds 4 KiB."));
        }
    }
    Err(invalid())
}

fn pair(line: &str) -> Result<(&str, &str)> {
    let (key, value) = line.split_once(':').ok_or_else(invalid)?;
    if key.is_empty() || !(value.is_empty() || value.starts_with(' ')) {
        return Err(invalid());
    }
    Ok((key, value.trim_matches(' ')))
}

// Accept one indentation level. Blank lines matter in descriptions.
fn nested<'a>(lines: &mut Lines<'a>, indent: &mut usize) -> Result<Option<&'a str>> {
    let Some(line) = lines.next_if(|s| s.is_empty() || s.starts_with(' ')) else {
        return Ok(None);
    };
    let text = line.trim_start_matches(' ');
    if !text.is_empty() {
        let spaces = line.len() - text.len();
        if *indent != 0 && spaces != *indent {
            return Err(invalid());
        }
        *indent = spaces;
    }
    Ok(Some(text))
}

fn plain(value: &str) -> Result<()> {
    // Decline collections, tags, anchors, aliases and ambiguous inline comments.
    if value.is_empty()
        || value.starts_with([
            '[', ']', '{', '}', ',', '&', '*', '#', '!', '|', '>', '%', '@', '\x60', '"', '\'',
        ])
        || value.starts_with("- ")
        || value.starts_with("? ")
        || matches!(value, "-" | "?" | "~")
        || value.eq_ignore_ascii_case("null")
        || value.contains(": ")
        || value.ends_with(':')
        || value.contains(" #")
    {
        return Err(invalid());
    }
    Ok(())
}

fn scalar(value: &str) -> Result<String> {
    let text = if value.starts_with('"') {
        // Double quotes accept JSON escapes. Discard decoder errors and
        // screen the decoded string as well as the original bytes.
        serde_json::from_str::<String>(value).map_err(|_| invalid())?
    } else if let Some(rest) = value.strip_prefix('\'') {
        let inner = rest.strip_suffix('\'').ok_or_else(invalid)?;
        if inner.split("''").any(|part| part.contains('\'')) {
            return Err(invalid());
        }
        inner.replace("''", "'")
    } else {
        plain(value)?;
        value.to_owned()
    };
    if text.trim().is_empty() || text.contains(['\r', '\n', '\t']) {
        return Err(invalid());
    }
    safe_text(&text)?;
    Ok(text)
}

fn description(value: &str, lines: &mut Lines<'_>) -> Result<String> {
    if value.starts_with(['"', '\'']) {
        return scalar(value);
    }
    let literal = matches!(value, "|" | "|-");
    let block = literal || matches!(value, ">" | ">-");
    let mut text = if block || value.is_empty() {
        String::new()
    } else {
        scalar(value)?
    };
    let mut indent = 0;
    let mut blanks = 0;
    while let Some(line) = nested(lines, &mut indent)? {
        if line.is_empty() {
            blanks += 1;
            continue;
        }
        if !block {
            plain(line)?;
        }
        if !text.is_empty() {
            if literal || blanks == 0 {
                text.push(if literal { '\n' } else { ' ' });
            }
            text.extend(std::iter::repeat_n('\n', blanks));
        }
        blanks = 0;
        text.push_str(line);
    }
    if text.trim().is_empty() {
        return Err(invalid());
    }
    safe_text(&text)?;
    Ok(text)
}

// Optional annotations are screened and discarded. They cannot supply
// instructions, flags, grants or tool settings to the caller.
fn metadata(lines: &mut Lines<'_>) -> Result<()> {
    let mut indent = 0;
    let mut keys = BTreeSet::new();
    while let Some(line) = nested(lines, &mut indent)? {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let (key, value) = pair(line)?;
        if !key
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
            || !keys.insert(key)
        {
            return Err(invalid());
        }
        scalar(value)?;
    }
    if keys.is_empty() {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn parse(data: &str) -> Result<Skill> {
    if data.len() > MAX_BYTES {
        return Err(Problem::exhausted("SKILL.md exceeds 16 KiB."));
    }
    safe_text(data)?;
    let (header, body) = sections(data)?;
    if header.contains('\t') || data.lines().any(|line| line.contains('\r')) {
        return Err(invalid());
    }
    if body.trim().is_empty() {
        return Err(Problem::blocked(
            "SKILL.md needs a Markdown instruction body.",
        ));
    }
    let (mut name, mut summary) = (None, None);
    let mut seen = BTreeSet::new();
    let mut lines = header.lines().peekable();
    while let Some(line) = lines.next() {
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        let (key, value) = pair(line)?;
        if !seen.insert(key) {
            return Err(Problem::blocked("Repeated SKILL.md field."));
        }
        match key {
            "name" => name = Some(scalar(value)?),
            "description" => summary = Some(description(value, &mut lines)?),
            "license" => {
                scalar(value)?;
            }
            "compatibility" if scalar(value)?.chars().count() <= 500 => {}
            "metadata" if value.is_empty() => metadata(&mut lines)?,
            "metadata" if value == "{}" => {}
            _ => return Err(invalid()),
        }
    }
    let name = name.ok_or_else(invalid)?;
    if name.len() > 64
        || name.starts_with('-')
        || name.ends_with('-')
        || name.contains("--")
        || !name
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
    {
        return Err(Problem::blocked(
            "Use a 1–64 character skill name with lowercase ASCII letters, digits and single internal hyphens.",
        ));
    }
    let description = summary.ok_or_else(invalid)?;
    if description.chars().count() > 1024 {
        return Err(Problem::blocked(
            "SKILL.md description exceeds 1,024 characters.",
        ));
    }
    Ok(Skill {
        name,
        description,
        body: body.to_owned(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::problem::Status;

    fn document(description: &str) -> String {
        format!("---\nname: review-2\ndescription: {description}\n---\n# Review\n")
    }

    #[test]
    fn metadata_is_inert_and_markdown_keeps_its_original_bytes() {
        let body = "\r\n# Review\r\n    Preserve indentation.\r\n---\r\n[Reference](notes.md)\r\n";
        let header = "---\r\nname: 'review-2'\r\nlicense: MIT\r\ncompatibility: NymCode\r\nmetadata:\r\n  author: sample\r\n  version: \"1.0\"\r\ndescription: >-\r\n  Review the\r\n  selected diff.\r\n---\r\n";
        let skill = parse(&format!("{header}{body}")).unwrap();
        assert_eq!(skill.name, "review-2");
        assert_eq!(skill.description, "Review the selected diff.");
        assert_eq!(skill.body, body);
    }

    #[test]
    fn supported_descriptions_are_decoded_as_text() {
        for (value, summary) in [
            ("Inspect C# code", "Inspect C# code"),
            ("'Review: team''s code'", "Review: team's code"),
            (r#""Review \u00e9tudes""#, "Review études"),
            ("Review the\n  selected file.", "Review the selected file."),
            ("\n  First\n  second", "First second"),
            (">\n  A\n  B\n\n  C", "A B\nC"),
            ("|-\n  A\n  B\n\n  C", "A\nB\n\nC"),
        ] {
            assert_eq!(parse(&document(value)).unwrap().description, summary);
        }
    }

    #[test]
    fn require_both_fields_a_regular_name_and_nonempty_markdown() {
        for text in [
            "",
            "name: review\ndescription: test",
            "---\nname: review\n---\nBody",
            "---\ndescription: test\n---\nBody",
            "---\nname: x\ndescription: x\n",
            "---\nname: x\ndescription: x\n---\n \t\n",
            "---\nname: x\ndescription: x\n---\nBody\roverwrite",
        ] {
            assert!(parse(text).is_err());
        }
        for name in [
            "", "a.b", "-one", "two-", "a--b", "Mixed", "use_me", "foo/bar", "'abc '", "é",
        ] {
            assert!(parse(&document("Check").replace("review-2", name)).is_err());
        }
        for len in [64, 65] {
            assert_eq!(
                parse(&document("Check").replace("review-2", &"a".repeat(len))).is_ok(),
                len == 64
            );
        }
    }

    #[test]
    fn ambiguous_yaml_and_authority_fields_are_blocked() {
        for value in [
            "",
            "null",
            "[]",
            "{}",
            "!include other",
            "*base",
            "&anchor text",
            "---\nname: x",
            "bad: mapping",
            "text # comment",
            "a\n  b\n    c",
            "a\n\thidden",
            "a\nname: other",
            "a\ndescription: again",
            "a\nallowed-tools: Edit",
            "a\nhooks:\n  run: test",
            "a\nmetadata:\n  first: hello\n  first: again",
            "a\nmetadata:\n  run:\n    task: do",
            "a\n<<: *defaults",
            "a\nhidden: x",
            "'bad'quote'",
            "\"unterminated",
        ] {
            assert!(parse(&document(value)).is_err(), "{value:?}");
        }
    }

    #[test]
    fn screen_raw_decoded_and_folded_text_without_echoing_it() {
        for text in [
            document(r#""\u0070assword=withheld""#),
            document(r#""\u202ewithheld""#),
            document(">\n  Bearer\n  withheld"),
            document("check\nmetadata:\n  key: 'password=withheld'"),
            format!("{}{}", document("check"), "\x1b[0mwithheld"),
            format!("{}{}", document("check"), "api_key=withheld"),
        ] {
            let error = parse(&text).err().unwrap();
            assert_eq!(error.status, Status::Blocked);
            assert!(!error.reason.contains("withheld"));
        }
    }

    #[test]
    fn byte_limits_and_unicode_character_limits_are_independent() {
        assert!(parse(&document(&"字".repeat(1024))).is_ok());
        assert!(parse(&document(&"字".repeat(1025))).is_err());
        let base = document("review");
        let full = base.clone() + &"x".repeat(MAX_BYTES - base.len());
        assert!(parse(&full).is_ok());
        assert_eq!(
            parse(&(full + "x")).err().unwrap().status,
            Status::Exhausted
        );
        let too_long = document(&format!("check\n# {}", "x".repeat(HEADER_BYTES)));
        assert_eq!(parse(&too_long).err().unwrap().status, Status::Exhausted);
    }
}
