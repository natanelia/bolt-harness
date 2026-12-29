#![allow(dead_code)]
use serde_json::{Value, json};
use std::{
    fs,
    io::{BufRead, BufReader, Write},
    path::{Path, PathBuf},
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
};
use tempfile::TempDir;

pub const SRC: &str = "export const label = \"Grey\";\nexport const saved = 42;\n";
pub const FIX: &[&str] = &[
    "fix",
    "Use Gray in the label",
    "--provider",
    "session",
    "--scope",
    "src",
    "--contract",
    "cases.json",
];
pub const ASK: &[&str] = &[
    "ask",
    "Where is the colour?",
    "--provider",
    "session",
    "--context",
    "src",
];
pub struct Repo {
    root: TempDir,
    pub work: PathBuf,
    pub state: PathBuf,
}
impl Repo {
    pub fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let work = root.path().join("checkout");
        let state = root.path().join("state");
        fs::create_dir_all(work.join("src")).unwrap();
        let repo = Self { root, work, state };
        repo.write("src/view.ts", SRC);
        repo.write("cases.json",json!({"kind":"text","cases":[
            {"name":"old label","path":"src/view.ts","literal":"Grey","before":1,"after":0},
            {"name":"new label","path":"src/view.ts","literal":"Gray","before":0,"after":1},
            {"name":"preserve value","path":"src/view.ts","literal":"saved = 42","before":1,"after":1}
        ]}).to_string());
        repo
    }
    pub fn outside(&self, name: &str) -> PathBuf {
        self.root.path().join(name)
    }
    pub fn write(&self, name: &str, data: impl AsRef<[u8]>) {
        let path = self.work.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, data).unwrap();
    }
    pub fn source(&self) -> String {
        fs::read_to_string(self.work.join("src/view.ts")).unwrap()
    }
    pub fn command(&self) -> Command {
        let mut c = Command::new(env!("CARGO_BIN_EXE_nymcode"));
        c.current_dir(&self.work)
            .arg("--json")
            .arg("--state")
            .arg(&self.state)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        c
    }
    pub fn run(&self, args: &[&str], actions: &[Value]) -> Run {
        let mut c = self.command();
        c.args(args);
        execute(c, actions)
    }
    pub fn check(&self, path: &Path, expected: Option<&str>) -> Run {
        let mut c = self.command();
        c.args([
            "check",
            "--scope",
            "src",
            "--contract",
            "cases.json",
            "--patch",
        ])
        .arg(path);
        if let Some(id) = expected {
            c.args(["--expected-revision", id]);
        }
        execute(c, &[])
    }
    pub fn fix(&self) -> Run {
        self.run(
            FIX,
            &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
        )
    }
    pub fn duplex(&self, args: &[&str]) -> Client {
        let mut child = self.command().args(args).spawn().unwrap();
        Client {
            input: child.stdin.take(),
            output: BufReader::new(child.stdout.take().unwrap()),
            child,
        }
    }
}

pub fn inspect(path: &str) -> Value {
    json!({"op":"inspect","path":path})
}
pub fn change(base: &str, span: &str, old: &str, new: &str) -> Value {
    json!({"op":"change","base":base,"edits":[{"span":span,"old":old,"new":new}]})
}
pub fn finish() -> Value {
    json!({"op":"finish","answer":"See the exported label. Runtime consumers are outside this selection.","refs":["s1"]})
}

pub struct Client {
    pub child: Child,
    input: Option<ChildStdin>,
    output: BufReader<ChildStdout>,
}
impl Client {
    pub fn send(&mut self, item: Value) {
        self.send_raw(&format!("{item}\n"));
    }
    pub fn send_raw(&mut self, chunk: &str) {
        let input = self.input.as_mut().unwrap();
        input.write_all(chunk.as_bytes()).unwrap();
        input.flush().unwrap();
    }
    pub fn read(&mut self) -> Value {
        let mut buf = String::new();
        assert!(
            self.output.read_line(&mut buf).unwrap() > 0,
            "missing response"
        );
        serde_json::from_str(&buf).unwrap()
    }
    pub fn wait_for(&mut self, name: &str) -> Value {
        for _ in 0..32 {
            let line = self.read();
            if line["event"] == name {
                return line;
            }
            assert_ne!(line["event"], "terminal", "{line}");
        }
        panic!("missing {name}");
    }
    pub fn close(mut self) -> i32 {
        self.input.take();
        self.child.wait().unwrap().code().unwrap()
    }
}
impl Drop for Client {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
pub struct Run {
    pub code: i32,
    pub events: Vec<Value>,
    pub text: String,
}
impl Run {
    pub fn last(&self) -> &Value {
        self.events.last().unwrap()
    }
    pub fn receipt(&self) -> &Value {
        &self.last()["receipt"]
    }
    pub fn task(&self) -> &str {
        self.last()["task"].as_str().unwrap()
    }
    pub fn revision(&self) -> &str {
        self.receipt()["candidate"].as_str().unwrap()
    }
    pub fn expect(&self, status: &str, code: i32) {
        assert_eq!(self.last()["status"], status, "{}", self.last());
        assert_eq!(self.code, code, "{}", self.last());
    }
}

pub fn execute(mut cmd: Command, actions: &[Value]) -> Run {
    let mut child = cmd.spawn().unwrap();
    if let Some(mut input) = child.stdin.take() {
        for item in actions {
            let _ = writeln!(input, "{item}");
        }
    }
    let result = child.wait_with_output().unwrap();
    assert!(
        result.stderr.is_empty(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let text = String::from_utf8(result.stdout).unwrap();
    let events: Vec<Value> = text
        .lines()
        .map(|s| serde_json::from_str(s).unwrap())
        .collect();
    assert_eq!(
        events.iter().filter(|v| v["event"] == "terminal").count(),
        1,
        "{text}"
    );
    let code = result.status.code().unwrap();
    for (i, v) in events.iter().enumerate() {
        assert_eq!(v["schema"], "bolt.event/1");
        assert_eq!(v["seq"], i + 1);
        if i + 1 == events.len() {
            assert_eq!(v["event"], "terminal");
            assert_eq!(v["exit"], code);
        }
    }
    Run { code, events, text }
}
