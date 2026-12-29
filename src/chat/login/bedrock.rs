//! Local sign-in and metered-session consent. Selection is prepared outside
//! Session and committed as one change only after all prompts succeed.
use super::{
    input::{choose, field},
    *,
};
use crate::{
    policy::Right,
    provider::{
        bedrock::{
            Auth, Method, Plan, REGIONS,
            profiles::{Files, Kind, Profiles},
            supported_region,
        },
        chatgpt::aws_vault::Saved,
    },
};
use std::{env, path::Path};

fn env_value(keys: &[&str]) -> Option<String> {
    keys.iter()
        .find_map(|key| env::var(key).ok().filter(|v| !v.is_empty()))
}
fn preferred_region() -> Option<String> {
    env_value(&["AWS_REGION", "AWS_DEFAULT_REGION"]).filter(|r| supported_region(r))
}

fn method_name(method: &Method) -> String {
    match method {
        Method::Profile(name) => format!("AWS profile {name}"),
        Method::Pasted => "Bedrock API key".into(),
        Method::EnvironmentKey => "Bedrock key from this terminal".into(),
        Method::EnvironmentIam => "AWS credentials from this terminal".into(),
    }
}

struct Menu<'a> {
    base: &'a Path,
    plain: bool,
    clock: &'a Clock,
    profiles: Profiles,
    saved: Option<Saved>,
    can_save: bool,
    warning: Option<&'static str>,
}
struct Selected {
    auth: Auth,
    plan: Plan,
}
impl<'a> Menu<'a> {
    fn load(base: &'a Path, plain: bool, clock: &'a Clock) -> Result<Self> {
        clock.guard()?;
        let limits = &clock.limits;
        limits.permit(Some(base), &[Right::Bedrock])?;
        let mut can_save = !limits.bare
            && !limits.no_history
            && limits.permit(Some(base), &[Right::Retain]).is_ok();
        let mut warning = None;
        let profiles = if limits.bare {
            Profiles::default()
        } else {
            Files::current()
                .and_then(|f| f.read(base))
                .unwrap_or_else(|_| {
                    warning = Some(
                        "Could not read the AWS files safely. Check their paths and permissions.",
                    );
                    Profiles::default()
                })
        };
        let saved = if can_save {
            Saved::read(base).unwrap_or_else(|_| {
                can_save = false;
                warning = Some("Saved sign-in unavailable. You can connect for this chat.");
                None
            })
        } else {
            None
        };
        Ok(Self {
            base,
            plain,
            clock,
            profiles,
            saved,
            can_save,
            warning,
        })
    }

    fn source(&self, setup: &Setup) -> Result<(Method, bool)> {
        let mut options: Vec<(String, Method, bool)> = vec![];
        let remembered = self.saved.as_ref().map(|s| &s.method);
        if let Some(name) = &setup.aws_profile {
            // An explicit profile must never degrade to the first available
            // credential, even if its file is missing or unreadable.
            if let Some(message) = self.warning.filter(|_| self.profiles.entries.is_empty()) {
                return Err(Problem::blocked(message));
            }
            let method = Method::Profile(name.clone());
            self.profiles.get(name)?;
            return Ok((method.clone(), remembered == Some(&method)));
        }
        let next = if matches!(setup.provider, Route::Bedrock) && setup.aws.explicit() {
            Some(setup.aws.method())
        } else {
            None
        };
        let preferred =
            env_value(&["AWS_PROFILE", "AWS_DEFAULT_PROFILE"]).filter(|n| !n.is_empty());
        if remembered == Some(&Method::Pasted) {
            options.push(("Saved Bedrock API key".into(), Method::Pasted, true));
        }
        for (name, p) in &self.profiles.entries {
            let method = Method::Profile(name.clone());
            let source = match p.kind() {
                Kind::Sso => "SSO · AWS CLI",
                Kind::Role => "Role · AWS CLI",
                Kind::Login => "AWS login · AWS CLI",
                Kind::Keys => "AWS profile",
                Kind::Bearer => "Bedrock key",
                Kind::Unsupported => "Custom setup",
                Kind::Missing => continue,
            };
            let region = p.region().map(|r| format!(" · {r}")).unwrap_or_default();
            let saved = remembered == Some(&method);
            options.push((format!("{name}  ·  {source}{region}"), method, saved));
        }
        for (key, method) in [
            ("AWS_BEARER_TOKEN_BEDROCK", Method::EnvironmentKey),
            ("AWS_ACCESS_KEY_ID", Method::EnvironmentIam),
        ] {
            if env::var_os(key).is_some() {
                options.push((
                    method_name(&method),
                    method.clone(),
                    remembered == Some(&method),
                ));
            }
        }
        options.sort_by_key(|(_, method, saved)| {
            if next.as_ref() == Some(method) {
                return 1;
            }
            if matches!(method, Method::Profile(n) if Some(n) == preferred.as_ref()) {
                return 2;
            }
            if *saved {
                return 3;
            }
            match method {
                Method::EnvironmentKey | Method::EnvironmentIam => 4,
                Method::Profile(n) if n == "default" => 5,
                _ => 6,
            }
        });
        options.push((
            "Paste a Bedrock API key  ·  hidden".into(),
            Method::Pasted,
            false,
        ));
        let labels = options
            .iter()
            .map(|(label, _, saved)| {
                if *saved {
                    format!("{label}  ·  saved")
                } else {
                    label.clone()
                }
            })
            .collect::<Vec<_>>();
        let detail = if let Some(warning) = self.warning {
            warning
        } else if self.clock.limits.bare {
            "Shared AWS files are off in --bare."
        } else if preferred.as_ref().is_some_and(|name| {
            !options
                .iter()
                .any(|(_, method, _)| matches!(method, Method::Profile(n) if n == name))
        }) {
            "Your preferred AWS profile is unavailable. Choose a sign-in method."
        } else if options.len() == 1 {
            "No AWS profile found. You can use a Bedrock API key."
        } else if !self.plain && options.len() > 2 {
            "Choose how to sign in. Type a profile name to filter."
        } else {
            "Choose how to sign in."
        };
        let index = choose("Amazon Bedrock", detail, &labels, 0, self.plain, self.clock)?;
        let (_, method, recall) = options.swap_remove(index);
        Ok((method, recall))
    }

    fn connect(&self, method: &Method, recall: bool) -> Result<Auth> {
        self.clock.guard()?;
        self.clock
            .limits
            .permit(Some(self.base), &[Right::Bedrock])?;
        match method {
            Method::EnvironmentIam => Auth::environment(true),
            Method::EnvironmentKey => Auth::environment(false),
            Method::Pasted if recall => {
                let saved = self
                    .saved
                    .as_ref()
                    .ok_or_else(|| Problem::blocked("Choose a saved key."))?;
                Auth::key(saved.unlock(self.base, self.clock)?)
            }
            Method::Pasted => Auth::key(field("Bedrock API key", true, self.plain, self.clock)?),
            Method::Profile(name) => {
                let p = self.profiles.get(name)?;
                if matches!(p.kind(), Kind::Role | Kind::Sso | Kind::Login) {
                    println!("  Checking {name} with AWS CLI v2…");
                }
                Auth::profile(name, &self.profiles, self.base, self.clock, |source| {
                    let selected = choose(
                        "AWS sign-in required",
                        &format!("Refresh {source} with AWS IAM Identity Center."),
                        &["Open browser".into(), "Cancel".into()],
                        0,
                        self.plain,
                        self.clock,
                    )?;
                    if selected == 1 {
                        return Err(input::cancelled());
                    }
                    println!("  Complete sign-in in your AWS browser window. Ctrl+C cancels.");
                    Ok(())
                })
            }
        }
    }
    fn region(&self, initial: Option<&str>) -> Result<String> {
        let labels = REGIONS.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        let current = REGIONS
            .iter()
            .position(|r| Some(*r) == initial)
            .unwrap_or_default();
        let n = choose(
            "AWS region",
            "Choose where to connect.",
            &labels,
            current,
            self.plain,
            self.clock,
        )?;
        Ok(labels[n].clone())
    }
    fn model(&self, mut region: String, preset: Option<&str>) -> Result<Plan> {
        loop {
            let mut models = choices(&region);
            if let Some(id) = preset
                && !models.iter().any(|(_, v)| v == id)
            {
                Plan::new(&region, id)?;
                models.insert(0, (id.into(), id.into()));
            }
            let mut labels = models
                .iter()
                .map(|(name, _)| name.clone())
                .collect::<Vec<_>>();
            labels.push("Enter a model or inference profile ID".into());
            labels.push(format!("Change region  ·  {region}"));
            let first = models
                .iter()
                .position(|(_, id)| Some(id.as_str()) == preset)
                .unwrap_or(0);
            let n = choose(
                "Bedrock model",
                &format!("{region}  ·  Choose a model enabled in your AWS account."),
                &labels,
                first,
                self.plain,
                self.clock,
            )?;
            if n < models.len() {
                return Plan::new(&region, &models[n].1);
            }
            if n == models.len() {
                let id = field(
                    "Model or inference profile ID",
                    false,
                    self.plain,
                    self.clock,
                )?;
                return Plan::new(&region, &id);
            }
            region = self.region(Some(&region))?;
        }
    }

    fn finish(&self, setup: &Setup) -> Result<Selected> {
        if matches!(setup.provider, Route::Bedrock)
            && !setup.allow_metered
            && setup
                .region
                .as_deref()
                .is_some_and(|r| !supported_region(r))
        {
            return Err(Problem::blocked(
                "Unsupported AWS region. Choose a supported commercial region.",
            ));
        }
        let (method, recall) = self.source(setup)?;
        let prior = self.saved.as_ref().filter(|_| recall);
        let mut auth = self.connect(&method, recall)?;
        let profile_region = match &method {
            Method::Profile(n) => self.profiles.get(n)?.region(),
            _ => {
                let name = env_value(&["AWS_PROFILE", "AWS_DEFAULT_PROFILE"]);
                self.profiles
                    .entries
                    .get(name.as_deref().unwrap_or("default"))
                    .and_then(|p| p.region())
            }
        }
        .map(str::to_owned);
        // Only startup flags pin a model. A profile selected in an existing
        // chat must not inherit the previous account's region or model.
        let requested = matches!(setup.provider, Route::Bedrock) && !setup.allow_metered;
        let explicit_model = if requested {
            setup.model.as_deref()
        } else {
            None
        };
        let region = setup
            .region
            .clone()
            .filter(|_| requested)
            .or_else(|| prior.map(|s| s.region.clone()))
            .or_else(preferred_region)
            .or(profile_region);
        let region = match region {
            Some(r) if supported_region(&r) => r,
            _ => self.region(None)?,
        };
        let mut plan = if let Some(id) = explicit_model.or_else(|| prior.map(|s| s.model.as_str()))
        {
            Plan::new(&region, id)?
        } else {
            self.model(region, None)?
        };
        loop {
            let same = prior.is_some_and(|p| p.model == plan.model && p.region == plan.region);
            let mut labels = vec![];
            let save = if self.can_save && !same {
                if self.saved.is_some() && !recall {
                    // Replacing a different saved account or key is opt-in.
                    labels.push("Use for this chat".to_owned());
                    labels.push("Use and replace saved Bedrock sign-in".to_owned());
                    Some(1)
                } else if method == Method::Pasted {
                    labels.push("Use for this chat".to_owned());
                    labels.push("Use and save key in NymCode vault".to_owned());
                    Some(1)
                } else {
                    labels.push("Use and remember selection".to_owned());
                    labels.push("Use for this chat".to_owned());
                    Some(0)
                }
            } else {
                labels.push("Use Bedrock for this chat".to_owned());
                None
            };
            let change = labels.len();
            labels.push("Change model or region".into());
            let details = format!(
                "{} · {}\n{}\nAWS bills your model calls. No dollar cap.\nInference profiles can route across regions.",
                method_name(&method),
                plan.region,
                plan.model
            );
            let n = choose(
                "Connect to Bedrock",
                &details,
                &labels,
                0,
                self.plain,
                self.clock,
            )?;
            if n == change {
                plan = self.model(plan.region.clone(), Some(&plan.model))?;
                continue;
            }
            self.clock.guard()?;
            self.clock
                .limits
                .permit(Some(self.base), &[Right::Bedrock])?;
            if Some(n) == save {
                auth.remember(self.base, self.clock, self.saved.as_ref(), &plan)?;
            } else if let Some(saved) = prior {
                auth.recall(saved)?;
            }
            auth.current(self.base)?;
            return Ok(Selected { auth, plan });
        }
    }
}

fn choices(region: &str) -> Vec<(String, String)> {
    // These are local shortcuts. Do not claim entitlement or probe the
    // customer's model access during sign-in.
    let prefix = match region.split('-').next() {
        Some("us") => "us",
        Some("eu") => "eu",
        _ => "global",
    };
    [
        ("Claude Sonnet 4.6", "claude-sonnet-4-6"),
        ("Claude Sonnet 5.5", "claude-sonnet-5-5"),
        ("Claude Haiku 5.5", "claude-haiku-5-5"),
        ("Claude Opus 5.5", "claude-opus-5-5"),
    ]
    .map(|(label, id)| (label.to_owned(), format!("{prefix}.anthropic.{id}")))
    .into()
}

impl Session {
    pub(super) fn login_aws(&mut self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        if self.setup.bedrock_budget.is_some() {
            return Err(Problem::blocked(
                "A planning budget pins this route. Open a new chat to change the AWS sign-in.",
            ));
        }
        let base = &self.setup.scope.base;
        ui.confirm_notice(clock)?;
        let (root, dir) = source::root(base)?;
        let identity = source::directory_id(&dir)?;
        let Selected { auth, plan } = Menu::load(&root, self.plain, clock)?.finish(&self.setup)?;
        let (again, dir) = source::root(base)?;
        if root != again || source::directory_id(&dir)? != identity {
            return Err(Problem::stale(
                "Your project changed during sign-in. Try /login bedrock again.",
            ));
        }
        clock.guard()?;
        clock.limits.permit(Some(&root), &[Right::Bedrock])?;
        self.reset_connection();
        self.setup.provider = Route::Bedrock;
        self.setup.model = Some(plan.model.clone());
        self.setup.region = Some(plan.region.clone());
        self.setup.allow_metered = true;
        self.limits.paid_api_limit_microusd = None;
        self.setup.aws = auth;
        let label = method_name(&self.setup.aws.method());
        ui.answer(
            &format!(
                "Bedrock selected · {label} · {}\n  {} · AWS charges apply to model calls.",
                plan.region, plan.model
            ),
            json!({}),
        )
    }

    pub(super) fn aws_status(&self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        if !self.setup.allow_metered {
            return ui.answer("Bedrock signed out. Use /login bedrock.", json!({}));
        }
        clock
            .limits
            .permit(Some(&self.setup.scope.base), &[Right::Bedrock])?;
        self.setup.aws.current(&self.setup.scope.base)?;
        ui.answer(
            &format!(
                "Amazon Bedrock · {} · {}\n  {} · AWS metered · Model access untested",
                method_name(&self.setup.aws.method()),
                self.setup.region.as_deref().unwrap_or("region unset"),
                self.setup.model.as_deref().unwrap_or("model unset")
            ),
            json!({}),
        )
    }
    pub(super) fn logout_aws(&mut self, ui: &mut Ui, clock: &Clock, all: bool) -> Result<Status> {
        let active = self.setup.aws.saved_id().map(str::to_owned);
        if matches!(self.setup.provider, Route::Bedrock) {
            self.reset_connection();
            self.setup.allow_metered = false;
            self.limits.paid_api_limit_microusd = Some(0);
        }
        let notice = if !clock.limits.bare
            && (all || active.is_some())
            && let Some(saved) = Saved::read(&self.setup.scope.base)?
            && (all || active.as_ref() == Some(&saved.id))
        {
            saved.forget(&self.setup.scope.base, clock)?;
            "Removed the Bedrock sign-in from NymCode."
        } else {
            "Disconnected from Bedrock for this chat."
        };
        ui.answer(
            &format!("{notice} AWS files and AWS sessions are unchanged."),
            json!({}),
        )
    }
}
