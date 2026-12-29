//! Only explicit, interactive account commands can change the model route.
//! Resolve a whole choice before replacing an active sign-in.
mod bedrock;
mod input;
use super::*;
use serde_json::json;

pub(super) enum Request {
    Status,
    Choose,
    ChatGpt,
    Bedrock,
    Disconnect { all: bool },
}

impl Request {
    pub(super) fn parse(arg: &str) -> Result<Self> {
        match arg {
            "" => Ok(Self::Choose),
            "status" => Ok(Self::Status),
            "openai" | "/openai" | "chatgpt" => Ok(Self::ChatGpt),
            "bedrock" | "/bedrock" | "amazon-bedrock" => Ok(Self::Bedrock),
            _ => Err(Problem::blocked(
                "Use /login or /login status. Choose /openai or /bedrock. Never paste credentials in chat.",
            )),
        }
    }
}
impl Session {
    fn reset_connection(&mut self) {
        self.memory = Memory::default();
        self.permissions = 0;
        self.bar.forget();
        self.setup.account = None;
        self.setup.model = None;
        self.setup.region = None;
        self.setup.aws_profile = None;
        self.setup.aws = Default::default();
        self.setup.allow_metered = false;
        self.limits.paid_api_limit_microusd = Some(0);
        self.setup.scope.from = None;
        self.setup.scope.fork = None;
        self.setup.scope.at = None;
        self.setup.follow = None;
        self.cursor = None;
        self.last_scan = None;
        self.last_folder = None;
        self.question = None;
        self.reviewed_last = false;
    }

    pub(super) fn login(
        &mut self,
        mut request: Request,
        ui: &mut Ui,
        clock: &Clock,
    ) -> Result<Status> {
        if let Request::Disconnect { all } = request {
            return self.logout_aws(ui, clock, all);
        }
        if !matches!(self.setup.provider, Route::ChatGpt | Route::Bedrock) {
            return Err(Problem::blocked(
                "This session uses another provider. Open a new chat to sign in.",
            ));
        }
        let aws = matches!(self.setup.provider, Route::Bedrock);
        if matches!(request, Request::Choose) {
            ui.confirm_notice(clock)?;
            let selected = input::choose(
                "Sign in",
                "",
                &[
                    "/openai   ·  ChatGPT plan".into(),
                    "/bedrock  ·  Amazon Bedrock".into(),
                ],
                usize::from(aws),
                self.plain,
                clock,
            )?;
            request = if selected == 0 {
                Request::ChatGpt
            } else {
                Request::Bedrock
            };
        }
        if aws && matches!(request, Request::Status) {
            return self.aws_status(ui, clock);
        }
        if matches!(request, Request::Bedrock) {
            return self.login_aws(ui, clock);
        }
        if self.setup.bedrock_budget.is_some() {
            return Err(Problem::blocked(
                "This chat has a Bedrock planning budget. Open a new chat to change providers.",
            ));
        }
        let plain = self.plain;
        let pending = &mut self.unfinished_confirmation;
        let status = chatgpt::chat_login(
            self.chatgpt_route.0.as_deref(),
            &self.setup.scope.base,
            matches!(request, Request::Status),
            ui,
            clock,
            |name, ui| {
                ui.event("login_preview", json!({}), &format!(
                    "  Sign in to ChatGPT · NymCode profile {name}\n  Open your browser and save this sign-in in NymCode’s private vault.\n  No project code is sent. Signing in makes no model request."
                ))?;
                ui.confirm_notice(clock)?;
                confirm::prompt(ui, clock, plain, pending, "Sign-in")?;
                Ok(())
            },
        )?;
        if aws && matches!(status, Status::Answered) {
            self.reset_connection();
            self.setup.provider = Route::ChatGpt;
            self.setup.account = self.chatgpt_route.0.clone();
            self.setup.model = self.chatgpt_route.1.clone();
        }
        Ok(status)
    }
}

#[cfg(test)]
mod tests {
    use super::Request;
    #[test]
    fn explicit_providers_only_and_no_credentials_in_commands() {
        assert!(matches!(Request::parse("status"), Ok(Request::Status)));
        for name in ["chatgpt", "openai", "/openai"] {
            assert!(matches!(Request::parse(name), Ok(Request::ChatGpt)));
        }
        for name in ["bedrock", "amazon-bedrock", "/bedrock"] {
            assert!(matches!(Request::parse(name), Ok(Request::Bedrock)));
        }
        for arg in [
            "--account dev",
            "second",
            "status\n/login",
            "status other",
            "--no-browser",
            "bedrock secret",
            "/openai secret",
            "openai extra",
            "//bedrock",
            "bedrock --profile work",
        ] {
            assert!(Request::parse(arg).is_err());
        }
    }
}
