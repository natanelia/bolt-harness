//! AWS Signature Version 4 for the single, fixed Bedrock Converse operation.
//! Pin the same service, path encoding and headers as the AWS SDK. There are
//! no user-supplied URLs, query parameters, redirects or alternate authorities.
use super::{Plan, Result, provider_error};
use ring::hmac;
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};
use zeroize::Zeroizing;

pub(super) struct Keys {
    pub id: Zeroizing<String>,
    pub secret: Zeroizing<String>,
    pub session: Option<Zeroizing<String>>,
}

pub(super) struct Headers {
    pub authorization: Zeroizing<String>,
    pub date: String,
    pub content_hash: String,
}

fn mac(key: &[u8], message: &str) -> Zeroizing<[u8; 32]> {
    let key = hmac::Key::new(hmac::HMAC_SHA256, key);
    let tag = hmac::sign(&key, message.as_bytes());
    Zeroizing::new(tag.as_ref().try_into().expect("SHA256 length"))
}

pub(super) fn leap(year: u64) -> bool {
    year.is_multiple_of(4) && (!year.is_multiple_of(100) || year.is_multiple_of(400))
}

// UTC is independent of the host locale, time zone and daylight savings.
// Keep the supported range small enough to reject a broken clock early.
pub(super) fn timestamp(t: SystemTime) -> Result<String> {
    let seconds = t
        .duration_since(UNIX_EPOCH)
        .ok()
        .map(|d| d.as_secs())
        .filter(|s| *s < 253402300800)
        .ok_or_else(|| provider_error("Check the system clock before connecting to AWS."))?;
    let mut days = seconds / 86400;
    let mut year = 1970;
    loop {
        let length = 365 + u64::from(leap(year));
        if days < length {
            break;
        }
        days -= length;
        year += 1;
    }
    let mut month = 1;
    for length in [
        31,
        28 + u64::from(leap(year)),
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ] {
        if days < length {
            break;
        }
        days -= length;
        month += 1;
    }
    Ok(format!(
        "{year:04}{month:02}{:02}T{:02}{:02}{:02}Z",
        days + 1,
        seconds / 3600 % 24,
        seconds / 60 % 60,
        seconds % 60
    ))
}

impl Keys {
    pub fn sign(&self, plan: &Plan, body: &str, now: SystemTime) -> Result<Headers> {
        let date = timestamp(now)?;
        let day = &date[..8];
        let region = &plan.region;
        let mut names = String::from("content-type;host;x-amz-content-sha256;x-amz-date");
        let content_hash = hex::encode(Sha256::digest(body.as_bytes()));
        // The model is already a single escaped URI segment on the wire.
        // Smithy canonicalizes '%' a second time for this service.
        let canonical_path = plan.path().replace('%', "%25");
        let mut request = Sha256::new();
        request.update(format!("POST\n{canonical_path}\n\ncontent-type:application/json\nhost:{}\nx-amz-content-sha256:{content_hash}\nx-amz-date:{date}\n",plan.host()));
        if let Some(token) = &self.session {
            names.push_str(";x-amz-security-token");
            request.update(b"x-amz-security-token:");
            request.update(token.as_bytes());
            request.update(b"\n");
        }
        request.update(format!("\n{names}\n{content_hash}"));
        let scope = format!("{day}/{region}/bedrock/aws4_request");
        let to_sign = format!(
            "AWS4-HMAC-SHA256\n{date}\n{scope}\n{}",
            hex::encode(request.finalize())
        );
        let prefix = Zeroizing::new(format!("AWS4{}", self.secret.as_str()));
        let dated = mac(prefix.as_bytes(), day);
        let regional = mac(&*dated, region);
        let service = mac(&*regional, "bedrock");
        let signing = mac(&*service, "aws4_request");
        let signature = hex::encode(*mac(&*signing, &to_sign));
        let authorization = Zeroizing::new(format!(
            "AWS4-HMAC-SHA256 Credential={}/{scope}, SignedHeaders={names}, Signature={signature}",
            self.id.as_str()
        ));
        Ok(Headers {
            authorization,
            date,
            content_hash,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;
    fn instant(seconds: u64) -> SystemTime {
        UNIX_EPOCH + Duration::from_secs(seconds)
    }

    #[test]
    fn utc_is_stable_across_leap_days_and_boundaries() {
        for (seconds, expected) in [
            (0, "19700101T000000Z"),
            (951782400, "20000229T000000Z"),
            (1709251199, "20240229T235959Z"),
            (1709251200, "20240301T000000Z"),
            (4107542400, "21000301T000000Z"),
            (253402300799, "99991231T235959Z"),
        ] {
            assert_eq!(timestamp(instant(seconds)).unwrap(), expected);
        }
        assert!(timestamp(instant(253402300800)).is_err());
        assert!(timestamp(UNIX_EPOCH - Duration::from_secs(1)).is_err());
    }

    #[test]
    fn matches_aws_smithy_for_both_iam_and_temporary_credentials() {
        // Independent @smithy/signature-v4 SignatureV4.sign fixtures, using
        // the actual encoded path, service "bedrock" and a fixed UTC instant.
        let plan = Plan::new("us-east-1", "amazon.example-v1:0").unwrap();
        for (token, expected) in [
            (
                None,
                "f78bc5e7616627c92934cdac2001ecbc06b139619b7851326292baac13e0cbe5",
            ),
            (
                Some("temporary-signing-test-token"),
                "ed9490dbdfc218d0ccb8325aa6db32509f02646910409beabbfd5c14fbf958d8",
            ),
        ] {
            let keys = Keys {
                id: Zeroizing::new("AKIDEXAMPLE012345678".into()),
                secret: Zeroizing::new("test-signing-only-not-an-aws-secret".into()),
                session: token.map(|s| Zeroizing::new(s.into())),
            };
            let result = keys
                .sign(&plan, r#"{"test":"hello"}"#, instant(1796134933))
                .unwrap();
            assert_eq!(result.date, "20261201T142213Z");
            assert_eq!(
                result.content_hash,
                "f5d02d1226a01fe2420e68a68c2fc69ec70c200b95b42a17380dc34742ace3ca"
            );
            assert_eq!(
                result.authorization.split_once("Signature=").unwrap().1,
                expected
            );
            assert_eq!(
                result.authorization.contains("x-amz-security-token"),
                token.is_some()
            );
        }
    }
}
