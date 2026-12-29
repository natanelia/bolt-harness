//! Development microbenchmark. Compile with bench_projection.py.
//! Only the instrumentation build replaces the allocator.
#[allow(dead_code)]
#[path = "../crates/nymcode-core/src/projection.rs"]
mod projection;

#[cfg(control_codec)]
use crate::control;
use projection::CONTEXT;
use serde_json::{Value, json};
#[cfg(not(measure_allocations))]
use std::time::Instant;
use std::{collections::VecDeque, hint::black_box};
const POLICY: &str = include_str!("../src/codex.txt");

#[cfg(measure_allocations)]
mod allocation {
    use std::alloc::{GlobalAlloc, Layout, System};
    use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};

    pub static LIVE: AtomicUsize = AtomicUsize::new(0);
    pub static PEAK: AtomicUsize = AtomicUsize::new(0);
    pub static TOTAL: AtomicUsize = AtomicUsize::new(0);
    pub static CALLS: AtomicUsize = AtomicUsize::new(0);
    pub struct Counter;

    fn acquire(n: usize) {
        let active = LIVE.fetch_add(n, Relaxed) + n;
        PEAK.fetch_max(active, Relaxed);
        TOTAL.fetch_add(n, Relaxed);
        CALLS.fetch_add(1, Relaxed);
    }

    // SAFETY: exactly forward pointers, layouts, alignment and lifetimes to
    // System. Accounting uses no allocations. Realloc is a single resize,
    // so this reports requested capacity, excluding internal allocator work.
    unsafe impl GlobalAlloc for Counter {
        unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
            let p = unsafe { System.alloc(layout) };
            if !p.is_null() {
                acquire(layout.size());
            }
            p
        }
        unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
            unsafe { System.dealloc(p, layout) };
            LIVE.fetch_sub(layout.size(), Relaxed);
        }
        unsafe fn realloc(&self, p: *mut u8, layout: Layout, n: usize) -> *mut u8 {
            let next = unsafe { System.realloc(p, layout, n) };
            if !next.is_null() {
                LIVE.fetch_sub(layout.size(), Relaxed);
                acquire(n);
            }
            next
        }
    }
    #[global_allocator]
    static ALLOC: Counter = Counter;

    pub fn measure(work: impl FnOnce()) -> (usize, usize, usize) {
        let live = LIVE.load(Relaxed);
        PEAK.store(live, Relaxed);
        TOTAL.store(0, Relaxed);
        CALLS.store(0, Relaxed);
        work();
        assert_eq!(live, LIVE.load(Relaxed));
        (
            PEAK.load(Relaxed) - live,
            TOTAL.load(Relaxed),
            CALLS.load(Relaxed),
        )
    }
}

fn body(content: Option<&str>, schema: &Value) -> Value {
    json!({
        "model":"fixture","store":false,"stream":true,"instructions":POLICY,
        "input":[{"role":"user","content":content}],
        "text":{"format":{"type":"json_schema","name":"nymcode_decision","strict":true,"schema":schema}}
    })
}

fn fields(turn: usize) -> Value {
    json!({"goal":"Examine the pricing rule and its callers.","mode":"ask","continued":false,
        "files":["rules.ts","order.ts"],"omissions":0,"base":"r0",
        "remaining_decisions":16-turn,"remaining_edits":0,"checks":{"baseline":null,"candidate":null,"required":null}})
}

// Original observation, trimming and JSON encoding path. Both arms take
// ownership of the same prepared views and pay for a fresh task's schema.
fn original(views: &[Value], schema: &Value, mut send: impl FnMut(usize, &str)) {
    let mut recent = VecDeque::new();
    for (i, v) in views.iter().enumerate() {
        let v = v.clone();
        black_box(serde_json::to_vec(&v).unwrap().len());
        recent.push_back(v);
        if recent.len() > 8 {
            recent.pop_front();
        }
        let mut state = fields(i);
        loop {
            state["recent"] = json!(recent.iter().collect::<Vec<_>>());
            if serde_json::to_vec(&state).unwrap().len() <= CONTEXT {
                break;
            }
            assert!(recent.len() > 1);
            recent.pop_front();
        }
        let prompt = format!("{POLICY}\n{}\n", serde_json::to_string(&state).unwrap());
        let content = prompt.strip_prefix(POLICY).unwrap().trim();
        let result = serde_json::to_string(&body(Some(content), schema)).unwrap();
        send(i, black_box(&result));
    }
}

macro_rules! encoder {
    ($name:ident,$implementation:ident) => {
        fn $name(views: &[Value], schema: &Value, mut send: impl FnMut(usize, &str)) {
            use $implementation::{Codec, History};
            let mut history = History::default();
            let codec = Codec::default();
            for (i, v) in views.iter().enumerate() {
                let v = v.clone();
                black_box(history.push(Some(i), &v).unwrap());
                drop(v);
                let prompt = history.render(fields(i), POLICY, |_, _| ()).unwrap();
                let result = codec
                    .render(true, "/input/0/content", prompt.content(), || {
                        body(None, schema)
                    })
                    .unwrap();
                send(i, black_box(&result));
            }
        }
    };
}
encoder!(fragments, projection);
#[cfg(control_codec)]
encoder!(previous, control);

pub fn main() {
    let schema: Value = serde_json::from_reader(std::io::stdin().lock()).unwrap();
    let n = std::env::args().nth(1).unwrap().parse::<usize>().unwrap();
    for (name, turns, text) in [
        ("one_short", 1, "total = price * n\n".repeat(8)),
        ("eight_short", 8, "total = price * n\n".repeat(24)),
        (
            "twelve_pages",
            12,
            "export const total = unit * qty;\n".repeat(366),
        ),
        ("escaped", 12, "return \"€\\\\a🙂\";\r\n".repeat(550)),
    ] {
        let views:Vec<_>=(0..turns).map(|i|
            json!({"op":"inspect","base":"r0","result":{"text":text,"span":format!("s{}",i+1),"start":1,"end":100,"path":"order.ts","more":true}})
        ).collect();
        let mut expected = vec![];
        original(&views, &schema, |_, result| {
            expected.push(result.to_owned())
        });
        let work = |new: bool| {
            let verify = |i: usize, result: &str| assert!(result == expected[i]);
            if new {
                fragments(&views, &schema, verify);
            } else {
                #[cfg(control_codec)]
                previous(&views, &schema, verify);
                #[cfg(not(control_codec))]
                original(&views, &schema, verify);
            }
        };
        for new in [false, true] {
            work(new);
        }
        for sample in 0..n {
            for new in [sample % 2 != 0, sample % 2 == 0] {
                #[cfg(measure_allocations)]
                let results = {
                    let (peak, total, calls) = allocation::measure(|| work(new));
                    json!({"peak_bytes":peak,"allocated_bytes":total,"allocations":calls})
                };
                #[cfg(not(measure_allocations))]
                let results = {
                    let start = Instant::now();
                    work(new);
                    json!({"ns":start.elapsed().as_nanos() as u64})
                };
                println!(
                    "{}",
                    json!({"case":name,"turns":turns,"arm":if new{"fragments"}else{"original"},
                    "bytes":expected.iter().map(String::len).sum::<usize>(),"pair":sample,"results":results})
                );
            }
        }
    }
}
