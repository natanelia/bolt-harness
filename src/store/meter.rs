//! Explicit, operator-priced planning budgets for AWS Converse. The journal
//! serializes all users of one budget ID inside a state directory. Neither a
//! rate card nor a local estimate establishes a provider invoice ceiling.
use super::*;
use crate::provider::bedrock::{MAX_OUTPUT, Plan};
use crate::source::regular_leaf;
use cap_fs_ext::MetadataExt;
use std::io::Seek;

// Two framed JSON records with fixed-width hex IDs and u64 amounts.
// Leave room for settlement before making the reservation durable.
const REQUEST_SPACE: usize = 1024;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Rates {
    pub schema: String,
    pub budget_id: String,
    pub region: String,
    pub model: String,
    pub account_label: String,
    pub valid_from_ms: u64,
    pub expires_ms: u64,
    pub limit_microusd: u64,
    pub max_input_tokens: u64,
    pub input_microusd_per_million: u64,
    pub output_microusd_per_million: u64,
    pub other_microusd_per_request: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub cache: Option<CachePrices>,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct CachePrices {
    pub read_microusd_per_million: u64,
    pub write_microusd_per_million: u64,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct CacheUsage {
    read: u64,
    write: u64,
}

impl Rates {
    pub fn read(path: &Path, project: &Path) -> Result<Self> {
        let text = crate::source::trusted_text(path, project, 4096)?;
        let rates: Self = crate::wire::parse(text.as_bytes())
            .map_err(|_| Problem::blocked("Expected a bolt.bedrock-budget/1 or /2 rate sheet."))?;
        rates.current()?;
        Ok(rates)
    }
    fn current(&self) -> Result<()> {
        if !(self.valid_from_ms..self.expires_ms).contains(&wall_ms()) {
            return Err(Problem::blocked(
                "The AWS rate sheet is not active. No dispatch.",
            ));
        }
        Ok(())
    }
    pub fn validate(&self, plan: &Plan) -> Result<()> {
        let schema = if self.cache.is_some() {
            "bolt.bedrock-budget/2"
        } else {
            "bolt.bedrock-budget/1"
        };
        if self.schema != schema
            || self.cache.is_some_and(|rates| {
                rates.read_microusd_per_million == 0 || rates.write_microusd_per_million == 0
            })
            || !valid_hex(&self.budget_id, 32)
            || self.region != plan.region
            || self.model != plan.model
            || self.account_label.len() > 64
            || !component_ok(&self.account_label)
            || self.valid_from_ms >= self.expires_ms
            || !(1..=10_000_000).contains(&self.max_input_tokens)
            || self.input_microusd_per_million == 0
            || self.output_microusd_per_million == 0
            || self.limit_microusd == 0
        {
            return Err(Problem::blocked(
                "Budget identity, time window, target, rates or capacity are invalid.",
            ));
        }
        self.ceiling()?;
        Ok(())
    }
    fn price(&self, input: u64, output: u64, split: Option<CacheUsage>) -> Result<u64> {
        let unaffordable = || Problem::blocked("Rates or usage exceed the supported range.");
        if input > self.max_input_tokens || output > MAX_OUTPUT {
            return Err(unaffordable());
        }
        let ordinary = self.input_microusd_per_million;
        let input_cost = match (self.cache, split) {
            (None, None) => input as u128 * ordinary as u128,
            (Some(prices), Some(cache)) => {
                let fresh = input
                    .checked_sub(cache.read)
                    .and_then(|n| n.checked_sub(cache.write))
                    .ok_or_else(unaffordable)?;
                // The classes are disjoint and sum to <= max_input_tokens.
                fresh as u128 * ordinary as u128
                    + cache.read as u128 * prices.read_microusd_per_million as u128
                    + cache.write as u128 * prices.write_microusd_per_million as u128
            }
            _ => {
                return Err(Problem::recovery(
                    "Cache usage does not match the selected AWS rate sheet.",
                ));
            }
        };
        self.with_output(input_cost, output)
    }

    fn with_output(&self, input_cost: u128, output: u64) -> Result<u64> {
        let terms = input_cost
            .checked_add(output as u128 * self.output_microusd_per_million as u128)
            .ok_or_else(damaged)?;
        (terms.div_ceil(1_000_000) + self.other_microusd_per_request as u128)
            .try_into()
            .map_err(|_| Problem::blocked("Rates exceed the supported range."))
    }
    pub fn ceiling(&self) -> Result<u64> {
        let mut highest = self.input_microusd_per_million;
        if let Some(cache) = self.cache {
            highest = highest
                .max(cache.read_microusd_per_million)
                .max(cache.write_microusd_per_million);
        }
        self.with_output(self.max_input_tokens as u128 * highest as u128, MAX_OUTPUT)
    }
    pub fn fits(&self, prior: u64) -> Result<()> {
        if prior
            .checked_add(self.ceiling()?)
            .is_none_or(|v| v > self.limit_microusd)
        {
            return Err(Problem::exhausted(
                "The shared planning budget cannot reserve another full Bedrock request. No dispatch.",
            ));
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Reservation {
    pub budget_id: String,
    pub committed_before_microusd: u64,
    pub reserved_microusd: u64,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Estimate {
    pub input: u64,
    pub output: u64,
    pub estimated_microusd: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    cache: Option<CacheUsage>,
}

impl Estimate {
    pub(super) fn matches(&self, tokens: Tokens) -> bool {
        self.input == tokens.input
            && self.output == tokens.output
            && match self.cache {
                Some(split) => {
                    tokens.cached_input == Some(split.read)
                        && tokens.written_input == Some(split.write)
                }
                None => {
                    tokens.cached_input.unwrap_or(0) == 0 && tokens.written_input.unwrap_or(0) == 0
                }
            }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Line {
    pub effect: String,
    pub reservation: Reservation,
    pub observed: Option<Estimate>,
}

impl Line {
    pub fn validate(&self, rates: &Rates) -> bool {
        valid_hex(&self.effect, 32)
            && self.reservation.budget_id == rates.budget_id
            && rates
                .fits(self.reservation.committed_before_microusd)
                .is_ok()
            && rates.ceiling().ok() == Some(self.reservation.reserved_microusd)
            && self.observed.as_ref().is_none_or(|e| {
                e.input <= rates.max_input_tokens
                    && e.output <= MAX_OUTPUT
                    && rates.price(e.input, e.output, e.cache).ok() == Some(e.estimated_microusd)
            })
    }
}

#[derive(Serialize, Deserialize)]
#[serde(tag = "event", rename_all = "snake_case", deny_unknown_fields)]
enum Entry {
    Open {
        rates: Rates,
    },
    Reserve {
        task: String,
        request: String,
        line: Line,
    },
    Settle {
        effect: String,
        estimate: Estimate,
    },
}

pub struct Meter {
    rates: Rates,
    source: PathBuf,
    project: PathBuf,
    journal: Journal,
    dir: Dir,
    spent: u64,
    pending: Option<Line>,
}

fn name(id: &str) -> Result<String> {
    if !valid_hex(id, 32) {
        return Err(Problem::blocked(
            "Use a 32-character lowercase hexadecimal budget ID.",
        ));
    }
    Ok(format!("meter-{id}.bin"))
}

#[derive(Default)]
struct Balance {
    rates: Option<Rates>,
    pending: Option<Line>,
    seen: std::collections::BTreeSet<String>,
    spent: u64,
    previous: [u8; 32],
    seq: u32,
}

impl Balance {
    fn restore(mut bytes: Frames<impl std::io::Read>) -> Result<Self> {
        let mut state = Self::default();
        while !bytes.is_empty() {
            state.seq += 1;
            let raw = bytes.next()?;
            let body = frames::decode(raw, state.seq, &state.previous)?;
            let entry: Entry = serde_json::from_slice(body).map_err(|_| damaged())?;
            state.previous = chain(raw);
            match entry {
                Entry::Open { rates } if state.seq == 1 => {
                    rates.validate(&Plan::new(&rates.region, &rates.model)?)?;
                    state.rates = Some(rates);
                }
                Entry::Reserve {
                    task,
                    request,
                    line,
                } if valid_hex(&task, 32)
                    && valid_hex(&request, 64)
                    && state.pending.is_none()
                    && line.observed.is_none()
                    && state.seen.insert(line.effect.clone())
                    && state
                        .rates
                        .as_ref()
                        .is_some_and(|rates| line.validate(rates))
                    && line.reservation.committed_before_microusd == state.spent =>
                {
                    state.pending = Some(line);
                }
                Entry::Settle { effect, estimate } => {
                    let mut line = state.pending.take().ok_or_else(damaged)?;
                    line.observed = Some(estimate.clone());
                    if line.effect != effect
                        || !line.validate(state.rates.as_ref().ok_or_else(damaged)?)
                    {
                        return Err(damaged());
                    }
                    state.spent = state
                        .spent
                        .checked_add(estimate.estimated_microusd)
                        .ok_or_else(damaged)?;
                }
                _ => return Err(damaged()),
            }
        }
        if state.rates.is_none() {
            return Err(damaged());
        }
        Ok(state)
    }
}

pub fn show(store: &Store, id: &str) -> Result<Value> {
    let balance = crate::source::with_journal(&store.dir, &name(id)?, LIMIT, |file, length| {
        Balance::restore(Frames::new(file, length))
    })?;
    let rates = balance.rates.unwrap();
    if rates.budget_id != id {
        return Err(damaged());
    }
    Ok(
        json!({"schema":"bolt.estimate/1","rates":rates,"estimated_microusd":balance.spent,
        "open_reservation":balance.pending,"requests":balance.seen.len(),"billed_microusd":null}),
    )
}

impl Meter {
    pub fn open(store: &Store, rates: Rates, source: PathBuf, project: &Path) -> Result<Self> {
        rates.current()?;
        let key = name(&rates.budget_id)?;
        let dir = &store.dir;
        let mut opts = OpenOptions::new();
        opts.read(true).append(true).follow(FollowSymlinks::No);
        #[cfg(unix)]
        cap_std::fs::OpenOptionsExt::custom_flags(&mut opts, libc::O_NONBLOCK | libc::O_NOCTTY);
        let (file, created) = match dir.symlink_metadata(&key) {
            Ok(m) if regular_leaf(&m, LIMIT) => {
                (dir.open_with(&key, &opts).map_err(|_| damaged())?, false)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                (create_file(dir, &key, true)?, true)
            }
            _ => return Err(damaged()),
        };
        let file = file.into_std();
        file.try_lock().map_err(|_| {
            Problem::blocked(
                "This planning budget is in use. Retry after the other task completes.",
            )
        })?;
        let mut file = File::from_std(file);
        let meta = file.metadata().map_err(|_| damaged())?;
        if !regular_leaf(&meta, LIMIT) {
            return Err(damaged());
        }
        let state = if created {
            Balance::default()
        } else {
            let state = crate::source::with_written(
                dir,
                &key,
                &mut file,
                meta.len() as usize,
                |file, length| Balance::restore(Frames::new(file, length)),
            )?;
            if state.rates.as_ref() != Some(&rates) {
                return Err(Problem::blocked(
                    "The budget ID is already bound to different rates or a different destination.",
                ));
            }
            if state.pending.is_some() {
                return Err(Problem::recovery(
                    "This budget has an unconfirmed request. Inspect nymcode budget before any further spend.",
                ));
            }
            state
        };
        file.seek(std::io::SeekFrom::End(0))
            .map_err(|_| damaged())?;
        let mut journal = Journal {
            file,
            seq: state.seq,
            previous: state.previous,
            written: meta.len() as usize,
            pending_directory: None,
        };
        if created {
            journal.append_value(
                &Entry::Open {
                    rates: rates.clone(),
                },
                true,
            )?;
            sync_dir(dir)?;
        }
        Ok(Self {
            rates,
            source,
            project: project.to_owned(),
            journal,
            dir: dir.try_clone().map_err(|_| damaged())?,
            spent: state.spent,
            pending: None,
        })
    }
    pub fn committed(&self) -> u64 {
        self.spent
    }
    pub fn guard(&self) -> Result<()> {
        if Rates::read(&self.source, &self.project)? != self.rates {
            return Err(Problem::blocked(
                "The selected planning budget changed. No dispatch.",
            ));
        }
        let disk = self
            .dir
            .symlink_metadata(name(&self.rates.budget_id)?)
            .map_err(|_| damaged())?;
        let held = self.journal.file.metadata().map_err(|_| damaged())?;
        if !regular_leaf(&disk, LIMIT)
            || !regular_leaf(&held, LIMIT)
            || disk.dev() != held.dev()
            || disk.ino() != held.ino()
            || disk.len() != self.journal.written as u64
        {
            return Err(damaged());
        }
        Ok(())
    }
    pub fn reserve(&mut self, task: &str, effect: &str, request: &str) -> Result<Line> {
        self.guard()?;
        if self.pending.is_some()
            || !valid_hex(task, 32)
            || !valid_hex(effect, 32)
            || !valid_hex(request, 64)
        {
            return Err(damaged());
        }
        if LIMIT.saturating_sub(self.journal.written) < REQUEST_SPACE {
            return Err(Problem::exhausted("Budget history is full. No dispatch."));
        }
        self.rates.fits(self.spent)?;
        let line = Line {
            effect: effect.into(),
            reservation: Reservation {
                budget_id: self.rates.budget_id.clone(),
                committed_before_microusd: self.spent,
                reserved_microusd: self.rates.ceiling()?,
            },
            observed: None,
        };
        self.journal.append_value(
            &Entry::Reserve {
                task: task.into(),
                request: request.into(),
                line: line.clone(),
            },
            true,
        )?;
        self.pending = Some(line.clone());
        Ok(line)
    }
    pub fn settle(&mut self, effect: &str, tokens: Tokens) -> Result<Estimate> {
        let line = self.pending.as_ref().ok_or_else(damaged)?;
        if line.effect != effect
            || tokens.input > self.rates.max_input_tokens
            || tokens.output > MAX_OUTPUT
        {
            return Err(Problem::recovery(
                "Reported usage exceeds the reserved terms. The request remains on hold.",
            ));
        }
        let cache = match (self.rates.cache, tokens.cached_input, tokens.written_input) {
            (Some(_), Some(read), Some(write)) => Some(CacheUsage { read, write }),
            (None, None | Some(0), None | Some(0)) => None,
            _ => {
                return Err(Problem::recovery(
                    "AWS cache prices or counters are missing. The request remains on hold. No retry.",
                ));
            }
        };
        let estimate = Estimate {
            input: tokens.input,
            output: tokens.output,
            cache,
            estimated_microusd: self.rates.price(tokens.input, tokens.output, cache)?,
        };
        self.journal.append_value(
            &Entry::Settle {
                effect: effect.into(),
                estimate: estimate.clone(),
            },
            true,
        )?;
        self.spent += estimate.estimated_microusd;
        self.pending = None;
        Ok(estimate)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    fn tokens(input: u64, output: u64) -> Tokens {
        Tokens {
            input,
            output,
            cached_input: None,
            written_input: None,
            write_lifetimes: None,
            reasoning: None,
        }
    }

    fn setup() -> (tempfile::TempDir, Store, Rates) {
        let tmp = tempfile::tempdir().unwrap();
        let project = tmp.path().join("project");
        fs::create_dir(&project).unwrap();
        let db = Store::open(Some(&tmp.path().join("state")), Some(&project), true).unwrap();
        let rates = Rates {
            schema: "bolt.bedrock-budget/1".into(),
            budget_id: "1".repeat(32),
            account_label: "fixture".into(),
            region: "us-east-1".into(),
            model: "test-v1".into(),
            valid_from_ms: wall_ms() - 1000,
            expires_ms: wall_ms() + 60_000,
            limit_microusd: 9202,
            max_input_tokens: 1000,
            input_microusd_per_million: 1_000_000,
            output_microusd_per_million: 2_000_000,
            other_microusd_per_request: 10,
            cache: None,
        };
        fs::write(
            tmp.path().join("rates.json"),
            serde_json::to_vec(&rates).unwrap(),
        )
        .unwrap();
        (tmp, db, rates)
    }
    fn open(tmp: &tempfile::TempDir, db: &Store, rates: &Rates) -> Result<Meter> {
        Meter::open(
            db,
            rates.clone(),
            tmp.path().join("rates.json"),
            &tmp.path().join("project"),
        )
    }
    #[cfg(unix)]
    #[test]
    fn changed_special_mode_stops_spending_and_reopen() {
        use cap_std::fs::PermissionsExt;
        let (tmp, db, rates) = setup();
        let mut m = open(&tmp, &db, &rates).unwrap();
        let key = name(&rates.budget_id).unwrap();
        let original = db.dir.read(&key).unwrap();
        let mut perms = m.journal.file.metadata().unwrap().permissions();
        perms.set_mode(0o1600);
        m.journal.file.set_permissions(perms).unwrap();
        assert!(
            m.reserve(&"a".repeat(32), &"2".repeat(32), &"3".repeat(64))
                .is_err()
        );
        drop(m);
        assert!(open(&tmp, &db, &rates).is_err());
        assert_eq!(original, db.dir.read(&key).unwrap());
    }

    #[test]
    fn reservation_and_settlement_always_fit_reserved_space() {
        let reserve = Entry::Reserve {
            task: "a".repeat(32),
            request: "b".repeat(64),
            line: Line {
                effect: "c".repeat(32),
                reservation: Reservation {
                    budget_id: "d".repeat(32),
                    committed_before_microusd: u64::MAX,
                    reserved_microusd: u64::MAX,
                },
                observed: None,
            },
        };
        let settle = Entry::Settle {
            effect: "c".repeat(32),
            estimate: Estimate {
                input: u64::MAX,
                output: u64::MAX,
                estimated_microusd: u64::MAX,
                cache: Some(CacheUsage {
                    read: u64::MAX,
                    write: u64::MAX,
                }),
            },
        };
        let first = frames::encode(&reserve, 1, &[0; 32], REQUEST_SPACE).unwrap();
        frames::encode(&settle, 2, &chain(&first), REQUEST_SPACE - first.len()).unwrap();
    }
    #[test]
    fn long_budget_reopens_and_keeps_its_spending_limit() {
        let (tmp, db, mut rates) = setup();
        rates.limit_microusd = rates.ceiling().unwrap() + 95 * rates.other_microusd_per_request;
        fs::write(
            tmp.path().join("rates.json"),
            serde_json::to_vec(&rates).unwrap(),
        )
        .unwrap();
        let mut m = open(&tmp, &db, &rates).unwrap();
        for n in 1..=96 {
            let effect = format!("{n:032x}");
            m.reserve(&"a".repeat(32), &effect, &"b".repeat(64))
                .unwrap();
            m.settle(&effect, tokens(0, 0)).unwrap();
        }
        drop(m);
        let mut m = open(&tmp, &db, &rates).unwrap();
        assert_eq!(m.committed(), 96 * rates.other_microusd_per_request);
        assert_eq!(
            m.reserve(&"a".repeat(32), &"d".repeat(32), &"b".repeat(64))
                .unwrap_err()
                .status,
            Status::Exhausted
        );
    }
    fn cache_sheet(tmp: &tempfile::TempDir, rates: &mut Rates) {
        rates.schema = "bolt.bedrock-budget/2".into();
        rates.limit_microusd = 20_000;
        rates.cache = Some(CachePrices {
            read_microusd_per_million: 100_000,
            write_microusd_per_million: 1_500_000,
        });
        fs::write(
            tmp.path().join("rates.json"),
            serde_json::to_vec(rates).unwrap(),
        )
        .unwrap();
    }

    #[test]
    fn reserve_the_highest_input_price_then_charge_each_class_exactly_once() {
        let (tmp, db, mut rates) = setup();
        cache_sheet(&tmp, &mut rates);
        let plan = Plan::new(&rates.region, &rates.model).unwrap();
        rates.validate(&plan).unwrap();
        let mut m = open(&tmp, &db, &rates).unwrap();
        let id = "b".repeat(32);
        let mut line = m.reserve(&"a".repeat(32), &id, &"c".repeat(64)).unwrap();
        assert_eq!(line.reservation.reserved_microusd, 9702);
        let usage = Tokens {
            cached_input: Some(100),
            written_input: Some(30),
            ..tokens(172, 17)
        };
        let e = m.settle(&id, usage).unwrap();
        assert_eq!(e.estimated_microusd, 141);
        assert!(e.matches(usage));
        assert!(!e.matches(Tokens {
            cached_input: Some(99),
            ..usage
        }));
        line.observed = Some(e);
        assert!(line.validate(&rates));
        line.observed.as_mut().unwrap().cache = Some(CacheUsage {
            read: 172,
            write: 1,
        });
        assert!(!line.validate(&rates));
        drop(m);
        assert_eq!(open(&tmp, &db, &rates).unwrap().committed(), 141);
        // Round once after summing, even when two cache components are fractional.
        assert_eq!(
            rates
                .price(2, 0, Some(CacheUsage { read: 1, write: 1 }))
                .unwrap(),
            12
        );
        let prices = rates.cache.as_mut().unwrap();
        prices.read_microusd_per_million = 2_000_000;
        assert_eq!(rates.ceiling().unwrap(), 10202);
        rates.cache.as_mut().unwrap().read_microusd_per_million = 0;
        assert!(rates.validate(&plan).is_err());
        rates.cache = None;
        assert!(rates.validate(&plan).is_err());
    }

    #[test]
    fn unsupported_pricing_or_unreported_cache_usage_leaves_the_full_reservation_open() {
        for (v2, usage) in [
            (
                false,
                Tokens {
                    cached_input: Some(1),
                    ..tokens(2, 1)
                },
            ),
            (
                false,
                Tokens {
                    written_input: Some(1),
                    ..tokens(2, 1)
                },
            ),
            (true, tokens(2, 1)),
            (
                true,
                Tokens {
                    cached_input: Some(0),
                    ..tokens(2, 1)
                },
            ),
            (
                true,
                Tokens {
                    written_input: Some(0),
                    ..tokens(2, 1)
                },
            ),
            (
                true,
                Tokens {
                    cached_input: Some(1),
                    written_input: Some(2),
                    ..tokens(2, 1)
                },
            ),
        ] {
            let (tmp, db, mut rates) = setup();
            if v2 {
                cache_sheet(&tmp, &mut rates);
            }
            let mut m = open(&tmp, &db, &rates).unwrap();
            let id = "b".repeat(32);
            m.reserve(&"a".repeat(32), &id, &"c".repeat(64)).unwrap();
            assert!(m.settle(&id, usage).is_err());
            drop(m);
            assert!(show(&db, &rates.budget_id).unwrap()["open_reservation"].is_object());
            assert!(open(&tmp, &db, &rates).is_err());
        }
    }

    #[test]
    fn lock_replay_and_exactly_once_settlement() {
        let (tmp, db, rates) = setup();
        let mut m = open(&tmp, &db, &rates).unwrap();
        assert!(open(&tmp, &db, &rates).is_err());
        let e = "2".repeat(32);
        let line = m.reserve(&"a".repeat(32), &e, &"3".repeat(64)).unwrap();
        assert_eq!(line.reservation.reserved_microusd, 9202);
        assert!(
            m.reserve(&"b".repeat(32), &"c".repeat(32), &"f".repeat(64))
                .is_err()
        );
        assert!(m.settle(&e, tokens(1001, 1)).is_err());
        assert_eq!(m.settle(&e, tokens(42, 17)).unwrap().estimated_microusd, 86);
        assert!(m.settle(&e, tokens(42, 17)).is_err());
        drop(m);
        assert_eq!(
            show(&db, &rates.budget_id).unwrap()["estimated_microusd"],
            86
        );
        let mut child = open(&tmp, &db, &rates).unwrap();
        assert_eq!(child.committed(), 86);
        assert_eq!(
            child
                .reserve(&"c".repeat(32), &"4".repeat(32), &"f".repeat(64))
                .unwrap_err()
                .status,
            Status::Exhausted
        );
        drop(child);
        let mut changed = rates;
        changed.limit_microusd += 100;
        assert!(open(&tmp, &db, &changed).is_err());
    }
    #[test]
    fn lost_response_and_corrupt_final_frame_never_refund_the_reservation() {
        let (tmp, db, rates) = setup();
        let mut m = open(&tmp, &db, &rates).unwrap();
        m.reserve(&"a".repeat(32), &"b".repeat(32), &"c".repeat(64))
            .unwrap();
        drop(m);
        let status = show(&db, &rates.budget_id).unwrap();
        assert_eq!(
            status["open_reservation"]["reservation"]["reserved_microusd"],
            9202
        );
        assert_eq!(
            open(&tmp, &db, &rates).err().unwrap().status,
            Status::Unresolved
        );
        let path = tmp
            .path()
            .join("state")
            .join(name(&rates.budget_id).unwrap());
        let data = fs::read(&path).unwrap();
        fs::write(&path, &data[..data.len() - 1]).unwrap();
        assert_eq!(
            open(&tmp, &db, &rates).err().unwrap().status,
            Status::Unresolved
        );
        assert!(show(&db, &rates.budget_id).is_err());
    }
    #[test]
    fn revoked_card_and_rounding() {
        let (tmp, db, mut rates) = setup();
        let mut m = open(&tmp, &db, &rates).unwrap();
        fs::write(tmp.path().join("rates.json"), "{}").unwrap();
        assert!(
            m.reserve(&"a".repeat(32), &"b".repeat(32), &"c".repeat(64))
                .is_err()
        );
        rates.input_microusd_per_million = 1;
        assert_eq!(rates.price(1, 0, None).unwrap(), 11);
        rates.output_microusd_per_million = u64::MAX;
        rates.other_microusd_per_request = u64::MAX;
        assert!(rates.ceiling().is_err());
    }
}
