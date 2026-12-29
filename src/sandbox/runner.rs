//! Run one script in the sealed, offline guest. Only the two pinned adapters
//! below select an interpreter. No command or file is opened on the host.
//! The guest can lie about a command, so this is never contract evidence.
use crate::{
    guest::{Request, ResponseBody},
    problem::{Problem, Result},
    source::{self, Files},
};
use serde_json::{Value, json};
use std::collections::BTreeMap;

// The checkpoint decoder (guest/archive.h) accepts 66 regular files,
// including task.json and one driver. The archive also charges directories.
const ARCHIVE_BYTES: usize = 512 * 1024;
pub(super) const SOURCE_COUNT: usize = 66 - 2;
const STREAM_BYTES: usize = 4096;
const PY: &str = "nymcode_sandbox_driver.py";
const JS: &str = "nymcode_sandbox_driver.mjs";
const FUNCTION: &str = "run";

// driver.py adds /src for the adapter import. Remove it before loading
// libraries. Never let an approved file replace the launch code.
const PY_DRIVER: &str = r#"import sys
sys.path.remove("/src")
import os
import selectors
import subprocess

def run(cwd, script, args, limit):
    cmd = ["/usr/bin/python3", "-B", "-S", "--", "/src/" + script, *args]
    # Child imports can use both sibling modules and virtual folder names.
    env = {"LANG": "C.UTF-8", "HOME": "/tmp", "PYTHONPATH": "/src"}
    with subprocess.Popen(cmd, cwd="/src/" + cwd, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        streams = [bytearray(), bytearray()]
        try:
            with selectors.DefaultSelector() as sel:
                for idx, pipe in enumerate((child.stdout, child.stderr)):
                    sel.register(pipe, selectors.EVENT_READ, idx)
                while sel.get_map():
                    for key, _ in sel.select():
                        buf = streams[key.data]
                        data = os.read(key.fd, limit + 1 - len(buf))
                        if not data:
                            sel.unregister(key.fd)
                        buf.extend(data)
                        if len(buf) > limit:
                            return "output-limit"
            code = child.wait()
            if code < 0:
                return "signal"
            return [code, streams[0].hex(), streams[1].hex()]
        finally:
            if child.poll() is None:
                child.kill()
"#;

const JS_DRIVER: &str = r#"import { spawnSync } from "node:child_process";

export function run(cwd, script, args, limit) {
    const child = spawnSync("/usr/bin/node", [
        "--no-warnings", "--experimental-strip-types", "--disable-wasm-trap-handler",
        "--max-old-space-size=48", "--v8-pool-size=1", "--", "/src/" + script, ...args
    ], {
        cwd: "/src/" + cwd,
        env: {LANG: "C.UTF-8", HOME: "/tmp", UV_THREADPOOL_SIZE: "1"},
        stdio: [0, "pipe", "pipe"],
        maxBuffer: 2 * limit
    });
    if (child.error?.code === "ENOBUFS") return "output-limit";
    if (child.error) throw child.error;
    if (child.stdout.length > limit || child.stderr.length > limit) return "output-limit";
    if (child.signal) return "signal";
    return [child.status, child.stdout.toString("hex"), child.stderr.toString("hex")];
}
"#;

pub(super) fn limit() -> Problem {
    Problem::exhausted(
        "The guest accepts 64 sources, 128 KiB per file and 512 KiB packed. Narrow the input.",
    )
}

// Mirror the newc frame emitted by guest::input. The guest transport
// rechecks the actual serialization before launch. Never drop a file to fit.
fn frame(name: usize, body: usize) -> usize {
    (110 + name + 1).next_multiple_of(4) + body.next_multiple_of(4)
}

fn validate(files: &Files, task: &Request) -> Result<()> {
    let request =
        serde_json::to_vec(task).map_err(|_| Problem::blocked("Invalid sandbox inputs."))?;
    if request.len() > 32 * 1024 {
        return Err(limit());
    }
    let mut bytes = frame("task.json".len(), request.len()) + frame("TRAILER!!!".len(), 0);
    let mut names = BTreeMap::new();
    for (path, body) in files {
        source::safe_text(path)?;
        if body.len() > source::FILE_CAP {
            return Err(limit());
        }
        for n in path
            .match_indices('/')
            .map(|(at, _)| at)
            .chain([path.len()])
        {
            let name = &path[..n];
            let is_dir = n != path.len();
            match names.insert(name.to_ascii_lowercase(), (name, is_dir)) {
                Some((old, true)) if is_dir && old == name => continue,
                Some(_) => return Err(Problem::blocked("Ambiguous guest source paths.")),
                None => bytes += frame("src/".len() + n, if is_dir { 0 } else { body.len() }),
            }
        }
        if bytes > ARCHIVE_BYTES {
            return Err(limit());
        }
        source::safe_text(body)?;
    }
    Ok(())
}

/// Resolve a virtual directory and a literal script relative to it. Arguments
/// after the script are data. The controller binds the returned pair to the
/// durable intent before starting a fresh guest.
pub(super) fn prepare(mut files: Files, cwd: &str, argv: &[String]) -> Result<(Request, Files)> {
    if files.len() > SOURCE_COUNT {
        return Err(limit());
    }
    let usage = || {
        Problem::partial(
            "Inspect the script first. Use python3 or node with a script relative to cwd (. for the project, ../lib or ../../lib, or a copy folder).",
        )
    };
    let [interpreter, entry, rest @ ..] = argv else {
        return Err(usage());
    };
    // The guest echoes the arguments in the same frame as both streams.
    // Leave room for JSON escaping and up to 16 KiB of hex data.
    if argv.len() > 256 || cwd.len() > 384 || argv.iter().map(String::len).sum::<usize>() > 8192 {
        return Err(Problem::exhausted(
            "Sandbox command exceeds the argument limit.",
        ));
    }
    let (driver, body) = match (interpreter.as_str(), entry.rsplit_once('.').map(|x| x.1)) {
        ("python" | "python3", Some("py")) => (PY, PY_DRIVER),
        ("node", Some("js" | "mjs" | "cjs" | "ts" | "mts" | "cts")) => (JS, JS_DRIVER),
        _ => return Err(usage()),
    };
    for arg in argv {
        source::safe_text(arg)?;
    }
    let cwd = if cwd.is_empty() { "." } else { cwd };
    let entry = entry.strip_prefix("./").unwrap_or(entry);
    let path = if cwd == "." {
        entry.to_string()
    } else {
        format!("{cwd}/{entry}")
    };
    source::valid_path(&path)?;
    if !files.contains_key(&path) {
        return Err(usage());
    }
    // Reserve the module stem too. A package must never win the import.
    for name in files.keys() {
        source::valid_path(name)?;
        let root = name.split('/').next().unwrap();
        if ["nymcode_sandbox_driver", PY, JS]
            .iter()
            .any(|d| root.eq_ignore_ascii_case(d))
        {
            return Err(Problem::blocked(
                "A source conflicts with the sandbox driver.",
            ));
        }
    }
    let task = Request {
        entry: driver.to_string(),
        function: FUNCTION.to_string(),
        inputs: vec![vec![
            json!(cwd),
            json!(path),
            json!(rest),
            json!(STREAM_BYTES),
        ]],
    };
    files.insert(driver.to_string(), body.into());
    validate(&files, &task)?;
    Ok((task, files))
}

fn invalid() -> Problem {
    Problem::partial("The guest did not return a complete sandbox command observation.")
}

fn stream(hex: &Value) -> Result<Option<String>> {
    let data = hex
        .as_str()
        .filter(|s| s.len() <= 2 * STREAM_BYTES)
        .ok_or_else(invalid)?;
    let bytes = hex::decode(data).map_err(|_| invalid())?;
    Ok(String::from_utf8(bytes)
        .ok()
        .filter(|s| source::safe_text(s).is_ok()))
}

pub(crate) fn observe(task: &Request, response: ResponseBody) -> Result<Value> {
    let [args] = task.inputs.as_slice() else {
        return Err(invalid());
    };
    let [row] = response.rows.as_slice() else {
        return Err(invalid());
    };
    if !matches!(args.as_slice(),
        [Value::String(_), Value::String(_), Value::Array(_), n] if *n == STREAM_BYTES)
        || !matches!(task.entry.as_str(), PY | JS)
        || task.function != FUNCTION
        || response.error.is_some()
        || response.line.is_some()
        || row.id != 0
        || row.kind != "return"
        || &row.after != args
    {
        return Err(invalid());
    }
    if row.value == "output-limit" {
        return Err(Problem::exhausted(
            "Sandbox output exceeded 4 KiB per stream. Narrow the command.",
        ));
    }
    if row.value == "signal" {
        return Err(Problem::partial(
            "The sandbox command was interrupted by a signal.",
        ));
    }
    let [code, stdout, stderr] = row.value.as_array().ok_or_else(invalid)?.as_slice() else {
        return Err(invalid());
    };
    let code = code.as_u64().filter(|n| *n <= 255).ok_or_else(invalid)?;
    let (stdout, stderr, withheld) = match (stream(stdout)?, stream(stderr)?) {
        (Some(out), Some(err)) => (out, err, false),
        _ => (String::new(), String::new(), true),
    };
    Ok(json!({"sandboxed":true, "verified":false, "code":code,
        "stdout":stdout, "stderr":stderr, "withheld":withheld}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{guest::Row, problem::Status};

    fn inputs() -> Files {
        Files::from([
            ("project/task.py".into(), "print(1)".into()),
            ("other/case.ts".into(), "console.log(1)".into()),
        ])
    }

    fn run(files: &Files, cwd: &str, args: &[&str]) -> Result<(Request, Files)> {
        prepare(
            files.clone(),
            cwd,
            &args.iter().copied().map(str::to_owned).collect::<Vec<_>>(),
        )
    }

    #[test]
    fn binds_typed_script_and_complete_read_only_view() {
        let input = inputs();
        for (cwd, argv, script, driver, code) in [
            (
                "project",
                ["python3", "./task.py"],
                "project/task.py",
                PY,
                PY_DRIVER,
            ),
            (
                "",
                ["python", "project/task.py"],
                "project/task.py",
                PY,
                PY_DRIVER,
            ),
            (
                ".",
                ["node", "other/case.ts"],
                "other/case.ts",
                JS,
                JS_DRIVER,
            ),
        ] {
            let (task, files) =
                run(&input, cwd, &[argv[0], argv[1], "literal; *", "--arg"]).unwrap();
            assert_eq!(task.entry, driver);
            assert_eq!(task.function, "run");
            assert_eq!(task.inputs.len(), 1);
            assert_eq!(task.inputs[0][0], if cwd.is_empty() { "." } else { cwd });
            assert_eq!(task.inputs[0][1], script);
            assert_eq!(task.inputs[0][2], json!(["literal; *", "--arg"]));
            assert_eq!(task.inputs[0][3], STREAM_BYTES);
            assert_eq!(files[driver].as_ref(), code);
            assert_eq!(files.len(), input.len() + 1);
            for (path, text) in &input {
                assert!(std::sync::Arc::ptr_eq(text, &files[path]));
            }
        }
    }

    #[test]
    fn refuses_host_paths_unapproved_entries_ambiguous_names_and_script_flags() {
        let input = inputs();
        for (cwd, cmd) in [
            (".", ["sh", "project/task.py"]),
            (".", ["python3", "-c"]),
            (".", ["python3", "/project/task.py"]),
            ("..", ["python3", "project/task.py"]),
            ("project", ["python3", "../project/task.py"]),
            ("project", ["node", "task.py"]),
            ("project", ["python3", "missing.py"]),
        ] {
            assert!(run(&input, cwd, &cmd).is_err());
        }
        for name in [
            PY,
            JS,
            "NYMCODE_Sandbox_Driver/__init__.py",
            "project/task.py/test.py",
            "PROJECT/lib.py",
            "other/Case.ts",
            ".git/file.py",
            "/another.py",
            "../file.py",
        ] {
            let mut files = input.clone();
            files.insert(name.into(), "pass".into());
            assert!(
                run(&files, "project", &["python3", "task.py"]).is_err(),
                "{name}"
            );
        }
        assert!(run(&input, "project", &["python3", "task.py", "API_KEY=123"]).is_err());
        assert!(
            run(
                &input,
                "project",
                &["python3", "task.py", &"x".repeat(8192)]
            )
            .is_err()
        );
    }

    #[test]
    fn charges_packed_bytes_including_driver_and_never_drops_a_source() {
        let call = |files: &Files| run(files, "project", &["python", "task.py"]);
        let mut files = inputs();
        for i in 0..3 {
            files.insert(
                format!("project/r{i}.txt"),
                "z".repeat(source::FILE_CAP).into(),
            );
        }
        assert!(
            call(&files).is_ok(),
            "A fitting input above 384 KiB was rejected"
        );
        files.insert("project/r3.txt".into(), "z".repeat(source::FILE_CAP).into());
        assert_eq!(call(&files).unwrap_err().status, Status::Exhausted);
        let mut files = inputs();
        for i in files.len()..SOURCE_COUNT {
            files.insert(format!("project/m{i}.py"), "".into());
        }
        assert_eq!(call(&files).unwrap().1.len(), 65);
        files.insert("project/extra.py".into(), "".into());
        assert_eq!(call(&files).unwrap_err().status, Status::Exhausted);
    }

    #[test]
    fn screens_both_streams_and_never_certifies_command_output() {
        let (task, _) = run(&inputs(), "project", &["python", "task.py"]).unwrap();
        let sample = |value| ResponseBody {
            error: None,
            line: None,
            rows: vec![Row {
                id: 0,
                kind: "return".into(),
                value,
                after: task.inputs[0].clone(),
            }],
        };
        let ok = sample(json!([23, hex::encode("user output ✓"), "61"]));
        let v = observe(&task, ok.clone()).unwrap();
        assert_eq!(
            v,
            json!({"sandboxed":true,"verified":false,"code":23,
                "stdout":"user output ✓","stderr":"a","withheld":false})
        );
        for bad in [
            hex::encode("bearer blocked"),
            "00".into(),
            "ff".into(),
            "1b5b".into(),
        ] {
            let v = observe(&task, sample(json!([0, "61", bad]))).unwrap();
            assert_eq!(v["verified"], false);
            assert_eq!(v["withheld"], true);
            assert_eq!(v["stdout"], "");
            assert_eq!(v["stderr"], "");
        }
        let mut wrong = ok.clone();
        wrong.rows[0].after[0] = json!("other");
        assert!(observe(&task, wrong).is_err());
        let mut twice = ok.clone();
        twice.rows.push(ok.rows[0].clone());
        assert!(observe(&task, twice).is_err());
        for bad in [
            json!("signal"),
            json!("output-limit"),
            json!([0, ""]),
            json!([0, "a", ""]),
            json!([256, "", ""]),
            json!([0, "", null]),
            json!([0, "", "00".repeat(STREAM_BYTES + 1)]),
        ] {
            assert!(observe(&task, sample(bad)).is_err());
        }
    }
}
