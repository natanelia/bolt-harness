//! Optional, local display only. Read the default x-codex limit family from
//! the approved response. Never use this to pace requests or decide authority.
use ureq::http::HeaderMap;

#[derive(Clone, Copy)]
struct Window {
    remaining: u8,
    until_ms: u64,
}

#[derive(Clone, Copy)]
pub(super) struct Reported {
    observed_ms: u64,
    five_hour: Option<Window>,
    weekly: Option<Window>,
}

/// One accepted direct response. These are per-request token counts.
/// They do not measure how much context the model has left.
#[derive(Clone, Copy)]
pub(crate) struct StatusSample {
    pub(crate) input_tokens: u64,
    pub(crate) output_tokens: u64,
    reported: Reported,
}

impl StatusSample {
    fn remaining(self, limit: Option<Window>, now_ms: u64) -> Option<u8> {
        let limit = limit?;
        (self.reported.observed_ms <= now_ms && now_ms < limit.until_ms).then_some(limit.remaining)
    }

    pub(crate) fn five_hour_remaining(self, now_ms: u64) -> Option<u8> {
        self.remaining(self.reported.five_hour, now_ms)
    }

    pub(crate) fn weekly_remaining(self, now_ms: u64) -> Option<u8> {
        self.remaining(self.reported.weekly, now_ms)
    }
}

const FIVE_HOURS: &str = "300";
const WEEK: &str = "10080";

// At most two values are inspected. Reject duplicates and bound validation
// before to_str scans the value. Unknown names are never enumerated.
fn one<'a>(headers: &'a HeaderMap, name: &'static str) -> Option<&'a str> {
    let values = headers.get_all(name);
    let mut it = values.iter();
    let value = it.next()?;
    if it.next().is_some() || value.as_bytes().len() > 20 {
        return None;
    }
    value.to_str().ok()
}

fn natural(s: &str) -> bool {
    !s.is_empty() && (s.len() == 1 || !s.starts_with('0')) && s.bytes().all(|b| b.is_ascii_digit())
}

// Floor remaining percentage without floating-point rounding. No signs,
// exponents, scientific notation, negatives, non-finite values or clamping.
fn remaining(used: &str) -> Option<u8> {
    let (digits, partial) = match used.split_once('.') {
        Some((digits, fraction)) => {
            if fraction.is_empty() || !fraction.bytes().all(|b| b.is_ascii_digit()) {
                return None;
            }
            (digits, fraction.bytes().any(|b| b != b'0'))
        }
        None => (used, false),
    };
    if !natural(digits) {
        return None;
    }
    let used = digits.parse::<u8>().ok()?.checked_add(u8::from(partial))?;
    100u8.checked_sub(used)
}

fn read_window(
    headers: &HeaderMap,
    now_ms: u64,
    minutes: u64,
    percent: &'static str,
    reset: &'static str,
) -> Option<Window> {
    let remaining = remaining(one(headers, percent)?)?;
    // A missing reset leaves only a historical observation. Never roll it
    // forward beyond one reported window or count a reset as a fresh quota.
    let end = now_ms.checked_add(minutes.checked_mul(60_000)?)?;
    let until_ms = if headers.contains_key(reset) {
        let value = one(headers, reset)?;
        if !natural(value) {
            return None;
        }
        let t = value.parse::<u64>().ok()?.checked_mul(1000)?;
        if t <= now_ms || t > end.saturating_add(999) {
            return None;
        }
        t.min(end)
    } else {
        end
    };
    Some(Window {
        remaining,
        until_ms,
    })
}

impl Reported {
    pub(super) fn capture(headers: &HeaderMap, now_ms: u64) -> Self {
        let primary = one(headers, "x-codex-primary-window-minutes");
        let secondary = one(headers, "x-codex-secondary-window-minutes");
        let window = |duration: &str| {
            let minutes = duration.parse::<u64>().ok()?;
            match (primary == Some(duration), secondary == Some(duration)) {
                (true, false) => read_window(
                    headers,
                    now_ms,
                    minutes,
                    "x-codex-primary-used-percent",
                    "x-codex-primary-reset-at",
                ),
                (false, true) => read_window(
                    headers,
                    now_ms,
                    minutes,
                    "x-codex-secondary-used-percent",
                    "x-codex-secondary-reset-at",
                ),
                // Two windows claiming the same duration are ambiguous.
                _ => None,
            }
        };
        Self {
            observed_ms: now_ms,
            five_hour: window(FIVE_HOURS),
            weekly: window(WEEK),
        }
    }

    pub(super) fn sample(self, input_tokens: u64, output_tokens: u64) -> StatusSample {
        StatusSample {
            input_tokens,
            output_tokens,
            reported: self,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ureq::http::HeaderValue;

    const NOW: u64 = 1_800_000_000_123;
    const MINUTES: &str = "x-codex-primary-window-minutes";
    const USED: &str = "x-codex-primary-used-percent";
    const RESET: &str = "x-codex-primary-reset-at";

    fn headers() -> HeaderMap {
        let mut h = HeaderMap::new();
        for (k, v) in [
            (MINUTES, "300"),
            (USED, "9.99"),
            (RESET, "1800000010"),
            ("x-codex-secondary-window-minutes", "10080"),
            ("x-codex-secondary-used-percent", "42"),
        ] {
            h.insert(k, HeaderValue::from_static(v));
        }
        h
    }

    fn sample(h: &HeaderMap) -> StatusSample {
        Reported::capture(h, NOW).sample(731, 24)
    }

    #[test]
    fn durations_decide_labels_and_reset_never_replenishes_a_limit() {
        let mut h = headers();
        let status = sample(&h);
        assert_eq!((status.input_tokens, status.output_tokens), (731, 24));
        assert_eq!(status.five_hour_remaining(NOW), Some(90));
        assert_eq!(status.five_hour_remaining(NOW - 1), None);
        assert_eq!(status.five_hour_remaining(1_800_000_010_000), None);
        assert_eq!(status.weekly_remaining(NOW), Some(58));
        assert_eq!(status.weekly_remaining(NOW + 604_800_000), None);
        h.insert(MINUTES, HeaderValue::from_static("10080"));
        assert_eq!(sample(&h).weekly_remaining(NOW), None);
        h.insert(
            "x-codex-secondary-window-minutes",
            HeaderValue::from_static("300"),
        );
        assert_eq!(sample(&h).five_hour_remaining(NOW), Some(58));
        assert_eq!(sample(&h).weekly_remaining(NOW), Some(90));
    }

    #[test]
    fn optional_headers_never_supply_a_context_size_or_a_default_quota() {
        let mut h = HeaderMap::new();
        for (k, v) in [
            ("x-codex-context-window", "200000"),
            ("x-ratelimit-limit-tokens", "900000"),
            ("x-other-primary-used-percent", "33"),
            (USED, "40"),
            (MINUTES, "240"),
        ] {
            h.insert(k, HeaderValue::from_static(v));
        }
        let status = sample(&h);
        assert_eq!((status.input_tokens, status.output_tokens), (731, 24));
        assert_eq!(status.five_hour_remaining(NOW), None);
        assert_eq!(status.weekly_remaining(NOW), None);
    }

    #[test]
    fn ambiguous_or_invalid_window_does_not_hide_the_other() {
        let bad = [
            "",
            "-1",
            "+2",
            "NaN",
            "inf",
            "1.",
            ".1",
            "10,20",
            "5e-1",
            "101",
            "100.01",
            "999",
            "001",
            "1.0000000000000000000000000",
        ];
        for value in bad {
            let mut h = headers();
            h.insert(USED, HeaderValue::from_static(value));
            assert_eq!(sample(&h).five_hour_remaining(NOW), None);
            assert_eq!(sample(&h).weekly_remaining(NOW), Some(58));
        }
        for name in [MINUTES, USED, RESET] {
            let mut h = headers();
            let same = h[name].clone();
            h.append(name, same);
            assert_eq!(sample(&h).five_hour_remaining(NOW), None);
        }
        for bad in [
            "0",
            "not-a-date",
            "1800000000",
            "1800000001000",
            "18446744073709551615",
        ] {
            let mut h = headers();
            h.insert(RESET, HeaderValue::from_static(bad));
            assert_eq!(sample(&h).five_hour_remaining(NOW), None);
        }
        for (value, expected) in [("0", 100), ("0.01", 99), ("100.0", 0), ("12.0", 88)] {
            let mut h = headers();
            h.insert(USED, HeaderValue::from_static(value));
            assert_eq!(sample(&h).five_hour_remaining(NOW), Some(expected));
        }
    }
}
