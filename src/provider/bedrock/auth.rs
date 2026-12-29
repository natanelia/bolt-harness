//! The chosen identity travels only in process memory. The task receives
//! a one-way pin for continuation, never the secret or its source file.
use super::{CredentialPin, Result, TOKEN, changed_key, profiles, provider_error, sigv4::Keys};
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
        if !printable(&value, 16384) {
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

#[cfg(test)]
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

pub(crate) struct Connection {
    pub(super) credentials: Credentials,
    pub(super) profile: Option<String>,
}

impl Auth {
    pub fn label(&self) -> &'static str {
        match self {
            Auth::Profile(_) => "AWS profile",
            Auth::Selected(a) if a.profile.is_some() => "AWS profile",
            _ => "environment key",
        }
    }
    pub fn explicit(&self) -> bool {
        !matches!(self, Self::Environment)
    }
    pub fn select(&mut self, base: &Path, clock: &Clock) -> Result<Option<String>> {
        clock.guard()?;
        clock
            .limits
            .permit(Some(base), &[crate::policy::Right::Bedrock])?;
        let Self::Profile(name) = self else {
            return Ok(None);
        };
        if !profiles::valid_name(name) {
            return Err(Problem::blocked("Select a valid AWS profile name."));
        }
        let profiles = profiles::Files::current()?.read(base)?;
        let profile = profiles.get(name)?;
        let region = profile.region().map(str::to_owned);
        *self = Self::Selected(Arc::new(Connection {
            credentials: profile.resolve()?,
            profile: Some(name.clone()),
        }));
        Ok(region)
    }
    fn connection(&self) -> Result<Arc<Connection>> {
        match self {
            Self::Environment => Ok(Arc::new(Connection {
                credentials: Credentials::bearer(env_secret(TOKEN).unwrap_or_default())?,
                profile: None,
            })),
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
