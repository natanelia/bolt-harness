package cli

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"bolt.local/bh/internal/reduce"
	"bolt.local/bh/internal/verify"
)

func TestReduceAndConfirm(t *testing.T) {
	dir := repo(t)
	root := t.TempDir()
	src := filepath.Join(root, "full.patch")
	out := filepath.Join(root, "result.patch")
	initial := "diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-bug\n+fixed\n"
	for _, name := range []string{"a", "b", "z"} {
		initial += "diff --git a/" + name + " b/" + name + "\nnew file mode 100644\n--- /dev/null\n+++ b/" + name + "\n@@ -0,0 +1 @@\n+irrelevant\n"
	}
	write(t, src, initial)
	plan := verify.Plan{Version: 1, Checks: []verify.Check{
		{Kind: "witness", Name: "bug", Argv: probe("fixed"), FailureExit: 1, FailureContains: "BUG: original flag"},
		{Kind: "final", Name: "full", Argv: probe("fixed")},
	}}
	args := []string{"reduce", "--json", "--repo", dir, "--patch", src, "--plan", savePlan(t, plan), "--out", out}
	code, text, stderr := invoke(args...)
	var result reduce.Result
	if err := json.Unmarshal([]byte(text), &result); err != nil || code != 0 || stderr != "" || result.OriginalFiles != 4 || len(result.Removed) != 3 || len(result.Report.Changes) != 1 || result.Report.Changes[0].Path != "flag.txt" || result.Status != "verified" || result.Exhausted {
		t.Fatal(code, err, text, stderr)
	}
	patch, err := os.ReadFile(out)
	if err != nil || strings.Contains(string(patch), "irrelevant") {
		t.Fatal(err, string(patch))
	}
	if r := run(t, dir, 0, append([]string{"--patch", out, "--"}, probe("fixed")...)...); r.Tree != result.Report.Tree {
		t.Fatal("export mismatch")
	}
	args[len(args)-1] = filepath.Join(root, "limited.patch")
	code, text, stderr = invoke(append(args, "--trials", "1")...)
	if err := json.Unmarshal([]byte(text), &result); err != nil || code != 0 || stderr != "" || !result.Exhausted || len(result.Trials) != 1 {
		t.Fatal(code, err, text, stderr)
	}
	args[len(args)-1] = filepath.Join(root, "rejected.patch")
	write(t, src, strings.Replace(initial, "+fixed", "+bad", 1))
	if code, _, _ := invoke(args...); code != 1 {
		t.Fatal("accepted invalid proposal")
	}
	if _, err := os.Stat(args[len(args)-1]); !os.IsNotExist(err) {
		t.Error("published unverified reduction")
	}
}

func TestEditUnchangedOriginal(t *testing.T) {
	dir := repo(t)
	root := t.TempDir()
	src := filepath.Join(dir, "package.json")
	write(t, src, "{\"version\":\"one\",\"other\":\"one\"}\n")
	for _, args := range [][]string{{"add", "package.json"}, {"-c", "user.name=Fixture", "-c", "user.email=fixture@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "package"}} {
		cmd := exec.Command("git", args...)
		cmd.Dir = dir
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatal(err, string(out))
		}
	}
	write(t, src, "dirty local contents")
	recipe := filepath.Join(root, "recipe.json")
	out := filepath.Join(root, "change.patch")
	pattern := `{"version":1,"operation":"json.set-string","paths":["**/*.json"],"pointer":"/version","from":"one","to":"two","expect":1}`
	args := append([]string{"edit", "--json", "--repo", dir, "--recipe", recipe, "--out", out, "--"}, probe("always")...)
	write(t, recipe, strings.Replace(pattern, "expect\":1", "expect\":2", 1))
	if code, _, _ := invoke(args...); code != 2 {
		t.Fatal("accepted wrong match count")
	}
	if _, err := os.Stat(out); !os.IsNotExist(err) {
		t.Fatal("unexpected output")
	}
	write(t, recipe, pattern)
	code, text, stderr := invoke(args...)
	if code != 0 || !strings.Contains(text, `"status":"verified"`) || stderr != "" {
		t.Fatal(code, text, stderr)
	}
	if content, err := os.ReadFile(src); err != nil || string(content) != "dirty local contents" {
		t.Error("dirty file overwritten")
	}
	if data, err := os.ReadFile(out); err != nil || !strings.Contains(string(data), `+{"version":"two","other":"one"}`) {
		t.Fatal(err, string(data))
	}
	if code, _, _ := invoke(args...); code != 2 {
		t.Fatal("allowed overwriting patch")
	}
}
