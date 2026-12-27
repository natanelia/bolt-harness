//! Explicit account commands. Never derive an account or another route
//! from a request, project file, model output or login argument.
use super::*;
use serde_json::json;

pub(super) enum Request {
    Status,
    Connect,
}

impl Request {
    pub(super) fn parse(arg: &str) -> Result<Self> {
        match arg {
            "" => Ok(Self::Connect),
            "status" => Ok(Self::Status),
            _ => Err(Problem::blocked(
                "Use /login or /login status. Never paste credentials here.",
            )),
        }
    }
}

impl Session {
    pub(super) fn login(&mut self, request: Request, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        if !matches!(self.setup.provider, Route::ChatGpt) {
            return Err(Problem::blocked(
                "This session uses another provider. Start a ChatGPT session to sign in.",
            ));
        }
        if matches!(request, Request::Connect) {
            self.memory = Memory::default();
            self.permissions = 0;
        }
        let plain = self.plain;
        let pending = &mut self.unfinished_confirmation;
        chatgpt::chat_login(
            self.setup.account.as_deref(),
            &self.setup.scope.base,
            matches!(request, Request::Status),
            ui,
            clock,
            |name, ui| {
                ui.event("login_preview", json!({}), &format!(
                    "  Sign in to ChatGPT · Bolt profile {name}\n  Open your browser and save this sign-in in Bolt’s private vault.\n  No project code is sent. Signing in makes no model request."
                ))?;
                ui.confirm_notice(clock)?;
                confirm::prompt(ui, clock, plain, pending, "Sign-in")?;
                Ok(())
            },
        )
    }
}

#[cfg(test)]
mod tests {
    use super::Request;

    #[test]
    fn status_is_the_only_accepted_argument() {
        assert!(matches!(Request::parse("status"), Ok(Request::Status)));
        for arg in [
            "--account dev",
            "second",
            "status\n/login",
            "status other",
            "--no-browser",
        ] {
            assert!(Request::parse(arg).is_err());
        }
    }
}
