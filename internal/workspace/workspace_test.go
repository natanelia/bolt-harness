package workspace

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func repo(t *testing.T) string {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "space κόσμος")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	gitcmd(t, dir, "init", "-q", "--template=")
	gitcmd(t, dir, "config", "core.autocrlf", "false")
	write(t, dir, "file.txt", "original\n")
	write(t, dir, ".gitignore", "ignored\n")
	gitcmd(t, dir, "add", ".")
	gitcmd(t, dir, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "start")
	return dir
}

func gitcmd(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	b, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v: %v %s", args, err, b)
	}
	return string(b)
}

func write(t *testing.T, dir, name, s string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, name), []byte(s), 0600); err != nil {
		t.Fatal(err)
	}
}
func read(t *testing.T, dir, name string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

func open(t *testing.T, dir string) *Session {
	t.Helper()
	s, err := Open(context.Background(), dir, "HEAD")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := s.Close(); err != nil {
			t.Error(err)
		}
	})
	return s
}

func TestTrees(t *testing.T) {
	ctx := context.Background()
	dir := repo(t)
	write(t, dir, "file.txt", "staged\n")
	gitcmd(t, dir, "add", "file.txt")
	write(t, dir, "file.txt", "working\n")
	write(t, dir, "ignored", "secret")
	write(t, dir, "new file", "\x00binary")
	before := read(t, dir, ".git/index")
	s := open(t, dir)
	for _, tc := range []struct {
		input Input
		want  string
		n     int
	}{
		{Input{Mode: "staged"}, "staged\n", 1}, {Input{Mode: "worktree"}, "working\n", 2}, {Input{Mode: "worktree", TrackedOnly: true}, "working\n", 1}, {Input{Mode: "revision", Rev: "HEAD"}, "original\n", 0},
	} {
		tree, err := s.Snapshot(ctx, tc.input)
		if err != nil {
			t.Fatal(err)
		}
		changes, err := s.Changes(ctx, s.BaseTree, tree)
		if err != nil || len(changes) != tc.n {
			t.Fatalf("changes: %v %v", changes, err)
		}
		if tc.n > 0 && (changes[0].Added != 1 || changes[0].Deleted != 1) {
			t.Fatal(changes)
		}
		if tc.n == 2 && !changes[1].Binary {
			t.Fatal(changes)
		}
		files, clean, err := s.Checkout(ctx, tree)
		if err != nil {
			t.Fatal(err)
		}
		if got := read(t, files, "file.txt"); got != tc.want {
			t.Errorf("got %q want %q", got, tc.want)
		}
		if _, err := os.Stat(filepath.Join(files, "ignored")); !os.IsNotExist(err) {
			t.Error("included ignored file")
		}
		write(t, files, "file.txt", "modified copy")
		clean()
		if tc.n > 0 {
			var b bytes.Buffer
			if err := s.Patch(ctx, s.BaseTree, tree, &b); err != nil {
				t.Fatal(err)
			}
			applied, err := s.Apply(ctx, s.BaseTree, &b)
			if err != nil || applied != tree {
				t.Fatalf("roundtrip: %s want %s %v", applied, tree, err)
			}
		}
	}
	if read(t, dir, "file.txt") != "working\n" || before != read(t, dir, ".git/index") {
		t.Fatal("source changed")
	}
}

func TestWorkingDeletionAndMode(t *testing.T) {
	ctx := context.Background()
	dir := repo(t)
	gitcmd(t, dir, "config", "core.filemode", "false")
	gitcmd(t, dir, "update-index", "--chmod=+x", "file.txt")
	write(t, dir, "file.txt", "changed\n")
	s := open(t, dir)
	for _, mode := range []string{"worktree", "staged"} {
		tree, err := s.Snapshot(ctx, Input{Mode: mode})
		if err != nil {
			t.Fatal(err)
		}
		changes, err := s.Changes(ctx, s.BaseTree, tree)
		if err != nil || len(changes) != 1 || changes[0].NewMode != "100755" {
			t.Fatalf("%s %#v %v", mode, changes, err)
		}
	}
	if err := os.Remove(filepath.Join(dir, "file.txt")); err != nil {
		t.Fatal(err)
	}
	tree, err := s.Snapshot(ctx, Input{Mode: "worktree"})
	if err != nil {
		t.Fatal(err)
	}
	changes, err := s.Changes(ctx, s.BaseTree, tree)
	if err != nil || len(changes) != 1 || changes[0].Kind != "D" {
		t.Fatalf("%#v %v", changes, err)
	}
}

func TestIgnoreAndLineEndings(t *testing.T) {
	dir := repo(t)
	gitcmd(t, dir, "config", "core.autocrlf", "true")
	excludes := filepath.Join(t.TempDir(), "globalignore")
	if err := os.WriteFile(excludes, []byte("private.env\n"), 0600); err != nil {
		t.Fatal(err)
	}
	gitcmd(t, dir, "config", "core.excludesFile", filepath.ToSlash(excludes))
	write(t, dir, "private.env", "do not include\n")
	write(t, dir, "file.txt", "original\r\n")
	s := open(t, dir)
	tree, err := s.Snapshot(context.Background(), Input{Mode: "worktree"})
	if err != nil || tree != s.BaseTree {
		t.Fatalf("CRLF/ignore mismatch: got %s want %s: %v", tree, s.BaseTree, err)
	}
}

func TestGitFilterAndHooksNotRun(t *testing.T) {
	dir := repo(t)
	sentinel := filepath.Join(t.TempDir(), "ran")
	// Both commands are benign sentinels. git ls-files must not materialize a
	// file through these developer-local settings.
	gitcmd(t, dir, "config", "filter.marker.clean", "echo ran > '"+filepath.ToSlash(sentinel)+"'; cat")
	gitcmd(t, dir, "config", "filter.marker.required", "true")
	gitcmd(t, dir, "config", "core.fsmonitor", "echo ran > '"+filepath.ToSlash(sentinel)+"'")
	write(t, dir, ".gitattributes", "*.txt filter=marker\n")
	write(t, dir, "file.txt", "delta\n")
	s := open(t, dir)
	ctx := context.Background()
	tree, err := s.Snapshot(ctx, Input{Mode: "worktree"})
	if err != nil {
		t.Fatal(err)
	}
	files, clean, err := s.Checkout(ctx, tree)
	if err != nil {
		t.Fatal(err)
	}
	defer clean()
	if read(t, files, "file.txt") != "delta\n" {
		t.Fatal("unexpected filtering")
	}
	if _, err := os.Stat(sentinel); !os.IsNotExist(err) {
		t.Fatal("project Git command ran")
	}
}

func TestRejectEscapingSymlink(t *testing.T) {
	dir := repo(t)
	s := open(t, dir)
	ctx := context.Background()
	patch := []byte("diff --git a/link b/link\nnew file mode 120000\n--- /dev/null\n+++ b/link\n@@ -0,0 +1 @@\n+../outside\n\\ No newline at end of file\n")
	tree, err := s.Apply(ctx, s.BaseTree, bytes.NewReader(patch))
	if err != nil {
		t.Fatal(err)
	}
	if _, clean, err := s.Checkout(ctx, tree); err == nil {
		clean()
		t.Fatal("escaping link accepted")
	}
}

func TestPatchTraversal(t *testing.T) {
	s := open(t, repo(t))
	for _, name := range []string{"../outside", ".git/config"} {
		patch := []byte("diff --git a/" + name + " b/" + name + "\nnew file mode 100644\n--- /dev/null\n+++ b/" + name + "\n@@ -0,0 +1 @@\n+text\n")
		if _, err := s.Apply(context.Background(), s.BaseTree, bytes.NewReader(patch)); err == nil {
			t.Fatalf("unsafe path %s accepted", name)
		}
	}
}

func TestLargeTreeAndReadOnlySource(t *testing.T) {
	if testing.Short() {
		t.Skip("large tree")
	}
	dir := repo(t)
	const n = 1200
	// Long names ensure more than one OS pipe buffer of records.
	for i := 0; i < n; i++ {
		name := fmt.Sprintf("new_%04d_%s.txt", i, strings.Repeat("part", 15))
		write(t, dir, name, "same\n")
	}
	index := read(t, dir, ".git/index")
	objects := gitcmd(t, dir, "count-objects", "-v")
	s := open(t, dir)
	tree, err := s.Snapshot(context.Background(), Input{Mode: "worktree"})
	if err != nil {
		t.Fatal(err)
	}
	changes, err := s.Changes(context.Background(), s.BaseTree, tree)
	if err != nil || len(changes) != n {
		t.Fatalf("got %d/%d changes: %v", len(changes), n, err)
	}
	if index != read(t, dir, ".git/index") || objects != gitcmd(t, dir, "count-objects", "-v") {
		t.Error("source index or object store changed")
	}
}
