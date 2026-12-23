package workspace

import (
	"bytes"
	"context"
	"os"
	"os/exec"
	"path/filepath"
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
