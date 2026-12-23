package cli

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"bolt.local/bh/internal/verify"
)

func TestProbe(t *testing.T) {
	if len(os.Args) < 4 || os.Args[2] != "--" {
		return
	}
	b, err := os.ReadFile("flag.txt")
	if err != nil {
		fmt.Fprint(os.Stderr, err)
		os.Exit(2)
	}
	switch os.Args[3] {
	case "fixed":
		if string(b) != "fixed\n" {
			fmt.Fprintln(os.Stderr, "BUG: original flag")
			os.Exit(1)
		}
	case "always":
	case "isolated":
		if string(b) != "fixed\n" {
			os.Exit(1)
		}
		if err := os.WriteFile("flag.txt", []byte("overwritten"), 0600); err != nil {
			os.Exit(2)
		}
	case "signal":
		if err := os.WriteFile(os.Args[4], nil, 0600); err != nil {
			os.Exit(2)
		}
		time.Sleep(300 * time.Millisecond)
	case "failure":
		fmt.Fprintf(os.Stderr, "error\x1b[2J\rtitle")
		os.Exit(1)
	default:
		os.Exit(5)
	}
	os.Exit(0)
}

func probe(args ...string) []string {
	return append([]string{os.Args[0], "-test.run=^TestProbe$", "--"}, args...)
}
func write(t *testing.T, path, s string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(s), 0600); err != nil {
		t.Fatal(err)
	}
}
func repo(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	write(t, filepath.Join(dir, "flag.txt"), "bug\n")
	for _, args := range [][]string{{"init", "-q", "--template="}, {"config", "core.autocrlf", "false"}, {"add", "flag.txt"}, {"-c", "user.name=Fixture", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "test"}} {
		cmd := exec.Command("git", args...)
		cmd.Dir = dir
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
	}
	write(t, filepath.Join(dir, "flag.txt"), "fixed\n")
	return dir
}
func invoke(args ...string) (int, string, string) {
	var stdout, stderr bytes.Buffer
	code := Main(context.Background(), args, strings.NewReader(""), &stdout, &stderr)
	return code, stdout.String(), stderr.String()
}
func run(t *testing.T, dir string, expected int, args ...string) verify.Report {
	t.Helper()
	code, out, err := invoke(append([]string{"check", "--json", "--repo", dir}, args...)...)
	if code != expected || err != "" {
		t.Fatalf("exit %d want %d, stdout=%s stderr=%s", code, expected, out, err)
	}
	var result verify.Report
	if e := json.Unmarshal([]byte(out), &result); e != nil || result.Version != 1 {
		t.Fatal(e, out)
	}
	return result
}
func savePlan(t *testing.T, p verify.Plan) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "plan.json")
	b, err := json.Marshal(p)
	if err != nil {
		t.Fatal(err)
	}
	write(t, path, string(b))
	return path
}

func TestProofAndIncrementalEvidence(t *testing.T) {
	dir := repo(t)
	state := t.TempDir()
	plan := verify.Plan{Version: 1, Checks: []verify.Check{
		{Name: "fast", Kind: "quick", Argv: probe("fixed"), Inputs: []string{"**/*.txt"}},
		{Name: "unrelated", Kind: "quick", Paths: []string{"**/*.css"}, Argv: probe("failure")},
		{Name: "regression", Kind: "witness", Argv: probe("fixed"), FailureExit: 1, FailureContains: "BUG: original flag"},
		{Name: "mutator", Kind: "final", Argv: probe("isolated")},
		{Name: "suite", Kind: "final", Argv: probe("fixed")},
	}}
	path := savePlan(t, plan)
	check := func() verify.Report { return run(t, dir, 0, "--plan", path, "--state", state, "--jobs", "2") }
	first := check()
	if first.Status != "verified" || first.Checks[0].Status != "pass" || first.Checks[1].Status != "skipped" || first.Checks[2].Baseline.ExitCode != 1 {
		t.Fatal(first)
	}
	write(t, filepath.Join(dir, "other.css"), "body {}\n")
	// An unrelated file changes the plan's selected paths, but never invalidates flag.txt.
	second := run(t, dir, 1, "--plan", path, "--state", state)
	if second.Checks[0].Status != "reused" || second.Checks[1].Status != "fail" || second.Checks[4].Status != "pass" {
		t.Fatal(second)
	}
	write(t, filepath.Join(dir, "other.txt"), "new\n")
	third := run(t, dir, 1, "--plan", path, "--state", state)
	if third.Checks[0].Status != "pass" {
		t.Fatal(third)
	}
	b, err := os.ReadFile(filepath.Join(dir, "flag.txt"))
	if err != nil || string(b) != "fixed\n" {
		t.Fatal("source changed")
	}
	code, out, _ := invoke("history", "--state", state, "--json")
	if code != 0 || strings.Contains(out, "BUG:") || !strings.Contains(out, first.RecordID) {
		t.Fatal(out)
	}
}

func TestWitnessRejectsWrongReason(t *testing.T) {
	dir := repo(t)
	for _, action := range []string{"always", "fixed"} {
		p := verify.Plan{Version: 1, Checks: []verify.Check{{Name: "example", Kind: "witness", Argv: probe(action), FailureExit: 1, FailureContains: "expected something else"}}}
		r := run(t, dir, 1, "--plan", savePlan(t, p))
		if r.Checks[0].Status != "fail" {
			t.Fatal(r)
		}
	}
}

func TestPolicyPreventsExecution(t *testing.T) {
	dir := repo(t)
	signal := filepath.Join(t.TempDir(), "started")
	p := verify.Plan{Version: 1, Policy: verify.Policy{Protect: []string{"flag.txt"}}, Checks: []verify.Check{{Name: "test", Kind: "final", Argv: probe("signal", signal)}}}
	r := run(t, dir, 1, "--plan", savePlan(t, p))
	if len(r.Violations) != 1 || r.Checks[0].Status != "skipped" {
		t.Fatal(r)
	}
	if _, err := os.Stat(signal); !os.IsNotExist(err) {
		t.Fatal("policy ran test")
	}
}

func TestCheckStale(t *testing.T) {
	dir := repo(t)
	signal := filepath.Join(t.TempDir(), "ready")
	done := make(chan error, 1)
	go func() {
		until := time.Now().Add(15 * time.Second)
		for time.Now().Before(until) {
			if _, err := os.Stat(signal); err == nil {
				done <- os.WriteFile(filepath.Join(dir, "flag.txt"), []byte("moved\n"), 0600)
				return
			}
			time.Sleep(5 * time.Millisecond)
		}
		done <- fmt.Errorf("test did not start")
	}()
	r := run(t, dir, 3, append([]string{"--"}, probe("signal", signal)...)...)
	if err := <-done; err != nil || r.Status != "stale" {
		t.Fatal(r, err)
	}
}

func TestDefaultAndFailure(t *testing.T) {
	dir := repo(t)
	if r := run(t, dir, 0); r.Status != "checked" {
		t.Fatal(r)
	}
	if r := run(t, dir, 1, "--require-verified"); r.Status != "failed" {
		t.Fatal(r)
	}
	if r := run(t, dir, 0, "--staged"); r.Status != "unchanged" {
		t.Fatal(r)
	}
	if r := run(t, dir, 2, "--staged", "--patch", "-"); r.Status != "error" {
		t.Fatal(r)
	}
	code, out, err := invoke(append([]string{"check", "--repo", dir, "--compare", "--"}, probe("failure")...)...)
	if code != 1 || strings.ContainsAny(out, "\x1b\r") || !strings.Contains(out, "also failed on base") || err != "" {
		t.Fatal(code, out, err)
	}
}
