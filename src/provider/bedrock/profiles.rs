//! The shared AWS files are operator inputs. Discovery never runs a helper,
//! executes a credential_process or uses a configured endpoint.
use super::{Credentials, Result, provider_error};
use crate::{problem::Problem, source};
use std::{
    collections::BTreeMap,
    env,
    path::{Path, PathBuf},
};
use zeroize::Zeroizing;

const MAX_FILE: usize = 512 * 1024;
const MAX_PROFILES: usize = 1024;

#[derive(Clone)]
pub(crate) struct Files {
    pub config: PathBuf,
    pub credentials: PathBuf,
}
fn invalid() -> Problem {
    Problem::blocked(
        "Check the format of the shared AWS files. NymCode needs unambiguous profile names and settings.",
    )
}
fn unsafe_file() -> Problem {
    Problem::blocked(
        "Cannot safely open the AWS files. Use regular files outside the project, owned by you, with absolute paths.",
    )
}

impl Files {
    pub fn current() -> Result<Self> {
        let path = |key, name: &str| {
            env::var_os(key)
                .map(PathBuf::from)
                .or_else(|| env::home_dir().map(|p| p.join(".aws").join(name)))
                .filter(|p| p.is_absolute())
                .ok_or_else(unsafe_file)
        };
        Ok(Self {
            config: path("AWS_CONFIG_FILE", "config")?,
            credentials: path("AWS_SHARED_CREDENTIALS_FILE", "credentials")?,
        })
    }

    pub fn read(&self, project: &Path) -> Result<Profiles> {
        let mut result = Profiles::default();
        result.stamp = self.visit(project, |text, shared| result.parse(text, shared))?;
        Ok(result)
    }

    // Freshness requires the exact same file bytes. Recheck them without
    // allocating another full table of credentials for every tool call.
    pub(super) fn fingerprint(&self, project: &Path) -> Result<[u8; 32]> {
        self.visit(project, |_, _| Ok(()))
    }

    fn visit(
        &self,
        project: &Path,
        mut visitor: impl FnMut(&str, bool) -> Result<()>,
    ) -> Result<[u8; 32]> {
        let mut stamp = [0u8; 32];
        for (file, shared) in [(&self.config, false), (&self.credentials, true)] {
            if !file.is_absolute() {
                return Err(unsafe_file());
            }
            match file.symlink_metadata() {
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
                Ok(meta) if meta.is_file() => {}
                _ => return Err(unsafe_file()),
            }
            let bytes =
                source::private_credentials(file, project, MAX_FILE).map_err(|_| unsafe_file())?;
            let text = std::str::from_utf8(&bytes).map_err(|_| invalid())?;
            stamp = crate::problem::digest_bytes(
                "bolt.aws.files/1",
                &[
                    &stamp,
                    &[u8::from(shared)],
                    file.as_os_str().as_encoded_bytes(),
                    &bytes,
                ],
            );
            visitor(text, shared)?;
        }
        Ok(stamp)
    }
}

#[derive(Default)]
pub(crate) struct Profiles {
    pub entries: BTreeMap<String, Profile>,
    restricted: bool,
    pub(super) stamp: [u8; 32],
}
type Fields = BTreeMap<String, Zeroizing<String>>;
#[derive(Default)]
pub(crate) struct Profile {
    config: Fields,
    credentials: Fields,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Kind {
    Keys,
    Bearer,
    Sso,
    Role,
    Login,
    Unsupported,
    Missing,
}

pub(crate) fn valid_name(name: &str) -> bool {
    !name.starts_with('-')
        && (1..=128).contains(&name.len())
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-@+:,=".contains(&b))
        && crate::source::safe_text(name).is_ok()
}
impl Profiles {
    fn parse(&mut self, text: &str, shared: bool) -> Result<()> {
        let mut section = None;
        let mut seen = std::collections::BTreeSet::new();
        for line in text.trim_start_matches('\u{feff}').lines() {
            let line = line.trim();
            if line.is_empty() || line.starts_with(['#', ';']) {
                continue;
            }
            if line.starts_with('[') {
                let section_name = line
                    .strip_prefix('[')
                    .and_then(|s| s.split_once(']'))
                    .filter(|(_, end)| end.trim().is_empty() || end.trim().starts_with(['#', ';']))
                    .map(|(s, _)| s.trim())
                    .ok_or_else(invalid)?;
                if matches!(
                    section_name.to_ascii_lowercase().as_str(),
                    "plugins" | "cli_plugins"
                ) {
                    self.restricted = true;
                }
                let name = if shared || section_name == "default" {
                    Some(section_name)
                } else {
                    section_name.strip_prefix("profile ").map(str::trim)
                };
                section = None;
                if let Some(name) = name {
                    let name = name
                        .strip_prefix('"')
                        .and_then(|s| s.strip_suffix('"'))
                        .unwrap_or(name);
                    if !valid_name(name) {
                        continue;
                    }
                    if !seen.insert(name) {
                        return Err(invalid());
                    }
                    self.entries.entry(name.to_owned()).or_default();
                    if self.entries.len() > MAX_PROFILES {
                        return Err(invalid());
                    }
                    section = Some(name);
                }
                continue;
            }
            // The external CLI sees the complete files and may understand
            // more INI dialects. Do not run it on executables, plugins,
            // custom trust roots, endpoint overrides or command history.
            if let Some((key, _)) = line.split_once(['=', ':'])
                && matches!(
                    key.trim().to_ascii_lowercase().as_str(),
                    "credential_process"
                        | "credential_source"
                        | "web_identity_token_file"
                        | "cli_history"
                        | "ca_bundle"
                        | "endpoint_url"
                        | "cli_legacy_plugin_path"
                )
            {
                self.restricted = true;
            }
            let Some(name) = section else {
                continue;
            };
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            let key = key.trim().to_ascii_lowercase();
            if !matches!(
                key.as_str(),
                "region"
                    | "aws_access_key_id"
                    | "aws_secret_access_key"
                    | "aws_session_token"
                    | "aws_security_token"
                    | "aws_bearer_token_bedrock"
                    | "credential_process"
                    | "credential_source"
                    | "source_profile"
                    | "role_arn"
                    | "sso_start_url"
                    | "sso_session"
                    | "sso_account_id"
                    | "sso_role_name"
                    | "web_identity_token_file"
                    | "login_session"
                    | "mfa_serial"
                    | "ca_bundle"
                    | "endpoint_url"
                    | "services"
            ) {
                continue;
            }
            let entry = self.entries.get_mut(name).expect("active profile");
            let fields = if shared {
                &mut entry.credentials
            } else {
                &mut entry.config
            };
            if fields
                .insert(key, Zeroizing::new(value.trim().to_owned()))
                .is_some()
            {
                return Err(invalid());
            }
        }
        Ok(())
    }
    pub(super) fn assert_current(&self, files: &Files, base: &Path) -> Result<()> {
        if files.fingerprint(base)? != self.stamp {
            return Err(super::changed_key());
        }
        Ok(())
    }
    pub(super) fn allow_helper<'a>(&'a self, name: &'a str) -> Result<Option<&'a str>> {
        let unsupported = || {
            Problem::blocked(
                "This profile needs a custom or interactive AWS helper. Choose a standard SSO or key profile, or enter a Bedrock API key.",
            )
        };
        if self.restricted || !valid_name(name) {
            return Err(unsupported());
        }
        let mut active = name;
        let mut entry = self.get(name)?;
        let selected = entry.kind();
        if !matches!(selected, Kind::Role | Kind::Sso | Kind::Login) {
            return Err(unsupported());
        }
        for _ in 0..8 {
            if entry.field("mfa_serial").is_some() {
                return Err(unsupported());
            }
            match entry.kind() {
                Kind::Keys | Kind::Login => return Ok(None),
                Kind::Sso => return Ok(Some(active)),
                Kind::Role if entry.field("role_arn").is_some() => {
                    let source = entry
                        .field("source_profile")
                        .filter(|s| valid_name(s))
                        .ok_or_else(unsupported)?;
                    active = source;
                    entry = self.get(source)?;
                }
                _ => return Err(unsupported()),
            }
        }
        Err(unsupported())
    }

    pub fn get(&self, name: &str) -> Result<&Profile> {
        self.entries.get(name).ok_or_else(||provider_error(
            "AWS profile unavailable. Check ~/.aws/config or ~/.aws/credentials, or choose another profile in /login bedrock."))
    }
}

impl Profile {
    fn field(&self, key: &str) -> Option<&str> {
        self.credentials
            .get(key)
            .or_else(|| self.config.get(key))
            .map(|s| s.as_str())
    }

    pub fn region(&self) -> Option<&str> {
        self.field("region")
            .filter(|value| super::supported_region(value))
    }

    pub fn kind(&self) -> Kind {
        let carries = |key| self.field(key).is_some();
        let full = [
            "aws_access_key_id",
            "aws_secret_access_key",
            "aws_session_token",
            "aws_security_token",
        ]
        .into_iter()
        .any(carries);
        let bearer = carries("aws_bearer_token_bedrock");
        let role = carries("role_arn") || carries("source_profile");
        let sso = carries("sso_start_url")
            || carries("sso_session")
            || carries("sso_account_id")
            || carries("sso_role_name");
        let login = carries("login_session");
        if [full, bearer, role, sso, login]
            .into_iter()
            .filter(|v| *v)
            .count()
            > 1
            || [
                "credential_process",
                "credential_source",
                "web_identity_token_file",
            ]
            .into_iter()
            .any(carries)
        {
            Kind::Unsupported
        } else if full {
            Kind::Keys
        } else if bearer {
            Kind::Bearer
        } else if sso {
            Kind::Sso
        } else if role {
            Kind::Role
        } else if login {
            Kind::Login
        } else {
            Kind::Missing
        }
    }

    pub(super) fn resolve(&self) -> Result<Credentials> {
        let f = if self.credentials.keys().any(|k| k.starts_with("aws_")) {
            &self.credentials
        } else {
            &self.config
        };
        let field = |key: &str| f.get(key).cloned();
        match self.kind() {
            Kind::Keys => Credentials::keys(
                field("aws_access_key_id"),
                field("aws_secret_access_key"),
                field("aws_session_token").or_else(|| field("aws_security_token")),
            ),
            Kind::Bearer => {
                Credentials::bearer(field("aws_bearer_token_bedrock").unwrap_or_default())
            }
            Kind::Missing => Err(provider_error(
                "This AWS profile has no credentials. Choose another profile or use a Bedrock API key.",
            )),
            Kind::Unsupported => Err(Problem::blocked(
                "This AWS profile mixes sign-in methods or requires an external credential process. Choose a single AWS profile or enter a Bedrock API key.",
            )),
            _ => Err(provider_error(
                "This AWS profile needs an AWS session. Use /login bedrock.",
            )),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn profile_sections_are_isolated_and_credentials_do_not_merge_partially() {
        let mut p = Profiles::default();
        p.parse("[default]\nregion = us-east-2\n[profile dev]\nregion = eu-west-1\n[profile team]\nsso_session = org\n[sso-session org]\nsso_region=us-east-1\n[profile unmixed]\naws_access_key_id = FAKEIDFORTESTS123456\naws_secret_access_key = fixturevalue\n",false).unwrap();
        p.parse("[dev]\r\naws_access_key_id=FAKEIDFORTESTS123456\naws_secret_access_key = example+secret/value==\naws_session_token = unexpired-test-token\n[unmixed]\naws_access_key_id=OTHERIDFORTEST12345\n",true).unwrap();
        assert_eq!(p.entries.len(), 4);
        assert_eq!(p.get("default").unwrap().region(), Some("us-east-2"));
        assert_eq!(p.get("dev").unwrap().region(), Some("eu-west-1"));
        assert_eq!(p.get("team").unwrap().kind(), Kind::Sso);
        let Credentials::Iam(keys) = p.get("dev").unwrap().resolve().unwrap() else {
            panic!()
        };
        assert_eq!(keys.secret.as_str(), "example+secret/value==");
        assert_eq!(keys.session.unwrap().as_str(), "unexpired-test-token");
        assert!(p.get("unmixed").unwrap().resolve().is_err());
        assert!(p.get("Dev").is_err());
    }
    #[test]
    fn helper_is_scoped_to_supported_profile_chains() {
        let mut p = Profiles::default();
        p.parse("[profile prod]\nsource_profile=dev\nrole_arn=one\n[profile dev]\nsso_session=team\n[profile loop]\nrole_arn=two\nsource_profile=loop\n",false).unwrap();
        assert_eq!(p.allow_helper("prod").unwrap(), Some("dev"));
        assert_eq!(p.allow_helper("dev").unwrap(), Some("dev"));
        assert!(p.allow_helper("loop").is_err());
        p.parse("[profile plugin]\ncredential_process : external", false)
            .unwrap();
        assert!(p.allow_helper("prod").is_err());
    }
    #[test]
    fn reject_ambiguous_settings_and_unsafe_inputs() {
        for text in [
            "[default]\nregion=x\nregion=y",
            "[profile foo]\n[profile foo]",
        ] {
            assert!(Profiles::default().parse(text, false).is_err());
        }
        let mut p = Profiles::default();
        p.parse("[profile no]\ncredential_process=foo\n[profile a]\nrole_arn=a\nsource_profile=b\n[profile b]\nlogin_session=example\n[profile bad/name]\n[profile --flags]\n",false).unwrap();
        assert_eq!(p.entries.len(), 3);
        assert!(p.get("no").unwrap().resolve().is_err());
        assert_eq!(p.get("a").unwrap().kind(), Kind::Role);
        assert_eq!(p.get("b").unwrap().kind(), Kind::Login);
        let temp = tempfile::tempdir().unwrap();
        let dir = temp.path();
        let files = Files {
            config: dir.join("config"),
            credentials: dir.join("empty"),
        };
        std::fs::write(&files.config, "[default]\nregion=us-west-2").unwrap();
        assert!(files.read(dir).is_err());
        let other = tempfile::tempdir().unwrap();
        assert_eq!(files.read(other.path()).unwrap().entries.len(), 1);
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(&files.config, &files.credentials).unwrap();
            assert!(files.read(other.path()).is_err());
        }
    }
}
