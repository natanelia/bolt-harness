//! The chosen identity travels only in process memory. The task receives
//! a one-way pin for continuation, never the secret or its source file.
use super::{CredentialPin, Result, TOKEN, changed_key, profiles, provider_error, sigv4::Keys};
use crate::provider::chatgpt::aws_vault::Saved;
use crate::{
    problem::{Problem, digest},
    runtime::Clock,
};
use std::{env, path::Path, sync::Arc};
use zeroize::Zeroizing;

pub(super) enum Credentials {
    Bearer(Zeroizing<String>),
    Iam(Keys),
}

fn printable(value: &str, cap: usize) -> bool {
    !value.is_empty() && value.len() <= cap && value.bytes().all(|b| b.is_ascii_graphic())
}

fn env_secret(name: &str) -> Option<Zeroizing<String>> {
    env::var(name).ok().map(Zeroizing::new)
}

impl Credentials {
    pub(super) fn bearer(value: Zeroizing<String>) -> Result<Self> {
        if value.len() < 16 || !printable(&value, 16384) {
            return Err(provider_error(
                "A Bedrock API key is missing or invalid. Use /login bedrock to select an AWS profile or enter a key.",
            ));
        }
        Ok(Self::Bearer(value))
    }

    pub(super) fn keys(
        id: Option<Zeroizing<String>>,
        secret: Option<Zeroizing<String>>,
        session: Option<Zeroizing<String>>,
    ) -> Result<Self> {
        let invalid = || {
            provider_error(
                "AWS credentials are incomplete. Check the access key, secret key and any temporary session token in the same source.",
            )
        };
        let id = id.ok_or_else(invalid)?;
        let secret = secret.ok_or_else(invalid)?;
        if !(16..=128).contains(&id.len())
            || !id.bytes().all(|b| b.is_ascii_alphanumeric())
            || !printable(&secret, 512)
            || secret.len() < 16
            || session.as_ref().is_some_and(|v| !printable(v, 16384))
            || id.starts_with("ASIA") && session.is_none()
        {
            return Err(invalid());
        }
        Ok(Self::Iam(Keys {
            id,
            secret,
            session,
        }))
    }

    fn identity(&self) -> Zeroizing<String> {
        match self {
            Self::Bearer(value) => value.clone(),
            Self::Iam(keys) => Zeroizing::new(digest(
                "bolt.aws.identity/1",
                &[
                    keys.id.as_bytes(),
                    keys.secret.as_bytes(),
                    keys.session.as_ref().map_or(&[], |t| t.as_bytes()),
                ],
            )),
        }
    }

    pub(super) fn exposed(&self, bytes: &[u8]) -> bool {
        let contains =
            |value: &Zeroizing<String>| memchr::memmem::find(bytes, value.as_bytes()).is_some();
        match self {
            Self::Bearer(token) => contains(token),
            Self::Iam(keys) => {
                contains(&keys.id)
                    || contains(&keys.secret)
                    || keys.session.as_ref().is_some_and(contains)
            }
        }
    }
}

#[derive(Clone, Default)]
pub(crate) enum Auth {
    // Old batch commands select only their bearer token. Do not let a
    // missing token silently switch an existing automation to an AWS user.
    #[default]
    Environment,
    Profile(String),
    Selected(Arc<Connection>),
}

impl PartialEq for Auth {
    fn eq(&self, other: &Self) -> bool {
        match (self, other) {
            (Self::Environment, Self::Environment) => true,
            (Self::Profile(a), Self::Profile(b)) => a == b,
            (Self::Selected(a), Self::Selected(b)) => Arc::ptr_eq(a, b),
            _ => false,
        }
    }
}

#[derive(Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Method {
    Profile(String),
    EnvironmentKey,
    EnvironmentIam,
    Pasted,
}
impl Method {
    pub fn label(&self) -> &'static str {
        match self {
            Self::Profile(_) => "AWS profile",
            Self::EnvironmentKey => "environment key",
            Self::EnvironmentIam => "environment IAM keys",
            Self::Pasted => "Bedrock API key",
        }
    }
}

pub(crate) struct Connection {
    pub(super) credentials: Credentials,
    method: Method,
    files: Option<[u8; 32]>,
    expires: Option<String>,
    saved: Option<String>,
}

impl Connection {
    pub(super) fn current(&self, project: &Path) -> Result<()> {
        super::aws_cli::fresh(self.expires.as_deref())?;
        if let Some(id) = &self.saved
            && Saved::read(project)?.as_ref().is_none_or(|s| s.id != *id)
        {
            return Err(Problem::blocked(
                "Your saved Bedrock sign-in changed. Reconnect with /login bedrock.",
            ));
        }
        if let Some(stamp) = self.files
            && profiles::Files::current()?.fingerprint(project)? != stamp
        {
            return Err(Problem::blocked(
                "Your AWS files changed. Reconnect with /login bedrock before sending another request.",
            ));
        }
        Ok(())
    }
}

impl Auth {
    pub fn remember(
        &mut self,
        project: &Path,
        clock: &Clock,
        previous: Option<&Saved>,
        plan: &super::Plan,
    ) -> Result<()> {
        let Self::Selected(connection) = self else {
            return Err(changed_key());
        };
        let selected = Arc::get_mut(connection).ok_or_else(changed_key)?;
        let secret = match (&selected.method, &selected.credentials) {
            (Method::Pasted, Credentials::Bearer(token)) => Some(token.as_str()),
            _ => None,
        };
        selected.current(project)?;
        selected.saved = Some(Saved::save(
            project,
            clock,
            previous,
            selected.method.clone(),
            plan,
            secret,
        )?);
        Ok(())
    }
    pub fn recall(&mut self, saved: &Saved) -> Result<()> {
        let Self::Selected(connection) = self else {
            return Err(changed_key());
        };
        let selected = Arc::get_mut(connection).ok_or_else(changed_key)?;
        if selected.method != saved.method {
            return Err(changed_key());
        };
        selected.saved = Some(saved.id.clone());
        Ok(())
    }
    pub fn method(&self) -> Method {
        match self {
            Self::Environment => Method::EnvironmentKey,
            Self::Profile(name) => Method::Profile(name.clone()),
            Self::Selected(c) => c.method.clone(),
        }
    }
    pub fn label(&self) -> &'static str {
        self.method().label()
    }
    pub fn saved_id(&self) -> Option<&str> {
        match self {
            Self::Selected(connection) => connection.saved.as_deref(),
            _ => None,
        }
    }
    pub fn explicit(&self) -> bool {
        !matches!(self, Self::Environment)
    }

    pub fn current(&self, base: &Path) -> Result<()> {
        self.connection()?.current(base)
    }

    pub fn select(&mut self, base: &Path, clock: &Clock) -> Result<Option<String>> {
        clock.guard()?;
        clock
            .limits
            .permit(Some(base), &[crate::policy::Right::Bedrock])?;
        match self {
            Self::Profile(name) => {
                if !profiles::valid_name(name) {
                    return Err(Problem::blocked("Select a valid AWS profile name."));
                }
                let profiles = profiles::Files::current()?.read(base)?;
                let region = profiles.get(name)?.region().map(str::to_owned);
                *self = Self::profile(name, &profiles, base, clock, |_| {
                    Err(super::aws_cli::sign_in_required())
                })?;
                Ok(region)
            }
            Self::Selected(_) => {
                self.current(base)?;
                Ok(None)
            }
            Self::Environment => Ok(None),
        }
    }

    pub fn profile(
        name: &str,
        profiles: &profiles::Profiles,
        base: &Path,
        clock: &Clock,
        approve_sso: impl FnOnce(&str) -> Result<()>,
    ) -> Result<Self> {
        use profiles::Kind;
        let profile = profiles.get(name)?;
        let (credentials, expires) = match profile.kind() {
            Kind::Role | Kind::Sso | Kind::Login => {
                let session = super::aws_cli::resolve(name, base, profiles, clock, approve_sso)?;
                (session.credentials, session.expires)
            }
            _ => (profile.resolve()?, None),
        };
        Ok(Self::Selected(Arc::new(Connection {
            credentials,
            method: Method::Profile(name.to_owned()),
            files: Some(profiles.stamp),
            expires,
            saved: None,
        })))
    }
    pub fn key(value: Zeroizing<String>) -> Result<Self> {
        Ok(Self::Selected(Arc::new(Connection {
            credentials: Credentials::bearer(value)?,
            method: Method::Pasted,
            files: None,
            expires: None,
            saved: None,
        })))
    }
    pub fn environment(iam: bool) -> Result<Self> {
        let credentials = if iam {
            Credentials::keys(
                env_secret("AWS_ACCESS_KEY_ID"),
                env_secret("AWS_SECRET_ACCESS_KEY"),
                env_secret("AWS_SESSION_TOKEN"),
            )?
        } else {
            Credentials::bearer(env_secret(TOKEN).unwrap_or_default())?
        };
        Ok(Self::Selected(Arc::new(Connection {
            credentials,
            method: if iam {
                Method::EnvironmentIam
            } else {
                Method::EnvironmentKey
            },
            files: None,
            expires: None,
            saved: None,
        })))
    }
    fn connection(&self) -> Result<Arc<Connection>> {
        match self {
            Self::Environment => Self::environment(false)?.connection(),
            Self::Profile(_) => Err(changed_key()),
            Self::Selected(connection) => Ok(connection.clone()),
        }
    }
    pub fn pin(&self, task: &str) -> Option<Box<CredentialPin>> {
        self.connection()
            .ok()
            .map(|c| Box::new(CredentialPin::new(task, &c.credentials.identity())))
    }
    pub fn continuation(
        &self,
        parent: &crate::store::Receipt,
        child: &crate::store::Receipt,
    ) -> Result<()> {
        let connection = self.connection().map_err(|_| changed_key())?;
        let identity = connection.credentials.identity();
        for r in [parent, child] {
            r.bedrock_pin
                .as_ref()
                .ok_or_else(changed_key)?
                .confirm(&r.task, &identity)?;
        }
        Ok(())
    }
    pub(super) fn open(&self, task: &str, pin: Option<&CredentialPin>) -> Result<Arc<Connection>> {
        let connection = self.connection()?;
        pin.ok_or_else(changed_key)?
            .confirm(task, &connection.credentials.identity())?;
        Ok(connection)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn session_tokens_are_bound_and_all_fields_are_withheld() {
        let login = |token: &str| {
            Credentials::keys(
                Some(Zeroizing::new("ASIAEXAMPLEFORTESTS1".into())),
                Some(Zeroizing::new("private-aws-synthetic-key".into())),
                Some(Zeroizing::new(token.into())),
            )
            .unwrap()
        };
        let account = login("temporary-value");
        let pin = CredentialPin::new("task", &account.identity());
        assert!(pin.confirm("task", &login("changed").identity()).is_err());
        for value in [
            "temporary-value",
            "ASIAEXAMPLEFORTESTS1",
            "private-aws-synthetic-key",
        ] {
            assert!(account.exposed(format!("example {value} reply").as_bytes()));
        }
        assert!(!account.exposed(b"ordinary request"));
        assert!(
            Credentials::keys(
                Some(Zeroizing::new("ASIAEXAMPLEFORTESTS1".into())),
                Some(Zeroizing::new("private-aws-synthetic-key".into())),
                None
            )
            .is_err()
        );
    }
}
