//! A developer may fill a single missing expectation on a reviewed input.
//! Nothing from the model, a previous task or the guest can supply it.
use super::*;
use crate::{policy::Right, problem::Status, runtime::Clock, ui::Ui};

pub(crate) struct Question {
    pub identity: String,
    index: usize,
    name: String,
    input: Value,
    before: Value,
    kind: &'static str,
}

fn missing() -> Problem {
    Problem::blocked(
        "Choose a function or text contract with exactly one missing after value. Existing expectations cannot be replaced.",
    )
}

impl Question {
    fn find(raw: &Value, identity: String) -> Result<Self> {
        let cases = raw
            .get("cases")
            .and_then(Value::as_array)
            .ok_or_else(missing)?;
        let mut gaps = cases
            .iter()
            .enumerate()
            .filter(|(_, row)| row.get("after").is_none());
        let (index, row) = gaps.next().ok_or_else(missing)?;
        if gaps.next().is_some() || !(1..=32).contains(&cases.len()) {
            return Err(missing());
        }
        let name = row["name"]
            .as_str()
            .filter(|s| name_ok(s))
            .ok_or_else(missing)?;
        let before = row.get("before").ok_or_else(missing)?;
        let (kind, input) = match raw["kind"].as_str() {
            Some("function")
                if row["args"].is_array()
                    && raw["entry"].is_string()
                    && raw["function"].is_string() =>
            {
                (
                    "return value",
                    json!({"entry":raw["entry"],"function":raw["function"],"args":row["args"]}),
                )
            }
            Some("text") if row["path"].is_string() && before.is_u64() => {
                match (row.get("literal"), row.get("measure")) {
                    (Some(Value::String(s)), None) => {
                        ("literal count", json!({"path":row["path"],"literal":s}))
                    }
                    (None, Some(v)) if v == "presence" => (
                        "file presence (0 or 1)",
                        json!({"path":row["path"],"measure":v}),
                    ),
                    _ => return Err(missing()),
                }
            }
            _ => return Err(missing()),
        };
        compact(&input)?;
        compact(before)?;
        source::safe_text(name)?;
        Ok(Self {
            identity,
            index,
            name: name.into(),
            input,
            before: before.clone(),
            kind,
        })
    }

    pub fn preview(path: &Path, root: &Path, clock: &Clock) -> Result<Self> {
        clock.admit_controller(false)?;
        clock.limits.permit(Some(root), &[Right::Read])?;
        let text = source::external(path, MAX_CONTRACT)?;
        let identity = digest("bolt.contract-file/1", &[text.as_bytes()]);
        let raw = crate::wire::parse(text.as_bytes()).map_err(|_| missing())?;
        let question = Self::find(&raw, identity)?;
        clock.guard()?;
        clock.limits.permit(Some(root), &[Right::Read])?;
        Ok(question)
    }

    pub fn show(&self, ui: &mut Ui, chat: bool) -> Result<Status> {
        let hint = if chat {
            "Use /expect JSON before the next /fix. The answer is for one submission."
        } else {
            "Use --expect 'ID=JSON' with this contract on check, fix or run."
        };
        let prompt = format!(
            "What {} should example {} ({}) have after the change?",
            self.kind,
            self.index + 1,
            self.name
        );
        let text = format!(
            "{prompt}\n  Input     {}\n  Before    {}\n  ID        {}\n  {hint}\n  Preview only. The task validates all checks before dispatch.",
            self.input, self.before, self.identity
        );
        ui.answer(&text, json!({"schema":"bolt.witness/1","question":prompt,"id":self.identity,
            "case":self.index+1,"input":self.input,"before":self.before,"model_calls":0,"host_changes":false}))
    }
}

pub(crate) fn answer(text: &str) -> Result<Value> {
    if text.len() > 2048 {
        return Err(Problem::exhausted("A test value exceeds 2 KiB."));
    }
    let value = crate::wire::parse(text.as_bytes()).map_err(|_| {
        Problem::blocked("Provide one unambiguous JSON value, including quotes around a string.")
    })?;
    compact(&value)?;
    Ok(value)
}

/// Only this function can fill a gap. Always decode the result through
/// the same typed wire limits and then validate the full acceptance plan.
pub(super) fn parse(
    text: &str,
    identity: &str,
    expected: Option<&str>,
) -> Result<(Contract, Option<usize>)> {
    let invalid = || {
        Problem::blocked(
            "Invalid contract. Use a function or text contract with before and after values.",
        )
    };
    let Some(expected) = expected else {
        let parsed = crate::wire::parse(text.as_bytes()).map_err(|_| {
            if let Ok(raw) = crate::wire::parse(text.as_bytes())
                && let Ok(question) = Question::find(&raw, identity.into()) {
                return Problem::blocked(format!(
                    "What should example {} ({}) return after the fix? Supply its exact after value in the contract, or use nymcode witness --contract FILE or /witness in chat.",
                    question.index + 1, question.name
                ));
            }
            invalid()
        })?;
        return Ok((parsed, None));
    };
    let (reviewed, input) = expected.split_once('=').ok_or_else(|| {
        Problem::blocked("Use --expect 'ID=JSON' with the full ID from nymcode witness.")
    })?;
    if reviewed != identity {
        return Err(Problem::stale(
            "The reviewed contract changed. Inspect the current witness before answering.",
        ));
    }
    let mut raw = crate::wire::parse(text.as_bytes()).map_err(|_| invalid())?;
    let question = Question::find(&raw, identity.into())?;
    let slot = question.index;
    raw["cases"][slot]["after"] = answer(input)?;
    let completed = raw.to_string();
    if completed.len() > MAX_CONTRACT {
        return Err(Problem::exhausted("Completed contract exceeds 32 KiB."));
    }
    source::safe_text(&completed)?;
    let plan = crate::wire::parse(completed.as_bytes()).map_err(|_| invalid())?;
    Ok((plan, Some(slot + 1)))
}

impl Frozen {
    pub(super) fn recorded_answer(&self) -> Result<Option<String>> {
        let Some(slot) = self.answered else {
            return Ok(None);
        };
        let value = slot
            .checked_sub(1)
            .and_then(|i| match &self.plan {
                Contract::Function { cases, .. } => cases.get(i).map(|c| c.after.to_string()),
                Contract::Text { cases } => cases.get(i).map(|c| c.after.to_string()),
                Contract::Suite { .. } => None,
            })
            .ok_or_else(|| Problem::stale("The recorded witness lost its example."))?;
        Ok(Some(format!("{}={value}", self.identity)))
    }
}
