// Package workspace builds private, immutable Git trees without changing the
// source repository's index, files, refs, worktree registrations or object store.
package workspace

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"

	"bolt.local/bh/internal/runner"
	"bolt.local/bh/internal/stream"
)

type git struct {
	dir string
	env []string
}

func newGit(dir string) git {
	env := runner.Environment(dir, nil)
	// Local repo configuration is only visible to the source plumbing. Never
	// import Git templates, global filters or implicit network fetches.
	env = append(env, "LC_ALL=C", "GIT_CONFIG_NOSYSTEM=1", "GIT_CONFIG_GLOBAL="+os.DevNull,
		"GIT_ATTR_NOSYSTEM=1", "GIT_NO_LAZY_FETCH=1", "GIT_OPTIONAL_LOCKS=0",
		"GIT_NO_REPLACE_OBJECTS=1", "GIT_ALLOW_PROTOCOL=", "GIT_LITERAL_PATHSPECS=1",
		"GIT_CEILING_DIRECTORIES=")
	return git{dir: dir, env: env}
}

func (g git) with(vars ...string) git {
	g.env = append(g.env[:len(g.env):len(g.env)], vars...)
	return g
}

func (g git) run(ctx context.Context, stdin io.Reader, stdout io.Writer, args ...string) error {
	opts := []string{"-c", "core.hooksPath=" + os.DevNull, "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
		"-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "core.attributesFile=" + os.DevNull,
		"-c", "color.ui=false", "-c", "core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol"}
	cmd := exec.Command("git", append(opts, args...)...)
	cmd.Dir = g.dir
	cmd.Env = g.env
	cmd.Stdin = stdin
	cmd.Stdout = stdout
	stderr := stream.New(8192)
	cmd.Stderr = stderr
	if err := runner.Run(ctx, cmd); err != nil {
		msg := strings.TrimSpace(stderr.Summary().Tail)
		if msg != "" {
			return fmt.Errorf("git %s: %w: %s", args[0], err, msg)
		}
		return fmt.Errorf("git %s: %w", args[0], err)
	}
	return nil
}

func (g git) text(ctx context.Context, args ...string) (string, error) {
	b := &stream.Limit{Max: 64 << 10}
	if err := g.run(ctx, nil, b, args...); err != nil {
		return "", err
	}
	return strings.TrimSuffix(string(b.Bytes()), "\n"), nil
}

func (g git) resolve(ctx context.Context, rev string) (string, error) {
	if rev == "" || strings.HasPrefix(rev, "-") {
		return "", fmt.Errorf("invalid revision %q", rev)
	}
	return g.text(ctx, "rev-parse", "--verify", "--end-of-options", rev+"^{commit}")
}

// Each path is NUL-delimited. No quoting, splitting by lines, or buffering
// entire large repository listings in the controller.
func (g git) records(ctx context.Context, fn func(string) error, args ...string) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	r, w := io.Pipe()
	done := make(chan error, 1)
	go func() { err := g.run(ctx, nil, w, args...); _ = w.Close(); done <- err }()
	sc := bufio.NewScanner(r)
	sc.Split(func(data []byte, atEOF bool) (int, []byte, error) {
		if i := bytes.IndexByte(data, 0); i >= 0 {
			return i + 1, data[:i], nil
		}
		if atEOF && len(data) > 0 {
			return 0, nil, io.ErrUnexpectedEOF
		}
		return 0, nil, nil
	})
	var err error
	for sc.Scan() {
		if err = fn(sc.Text()); err != nil {
			break
		}
	}
	if err == nil {
		err = sc.Err()
	}
	_ = r.Close()
	if err != nil {
		cancel()
		<-done
		return err
	}
	return <-done
}

// Session owns all scratch state. The caller must Close it once all checks finish.
type Session struct {
	fileMode             bool
	autoCRLF             string
	Root, Base, BaseTree string
	baseRef              string
	tmp                  string
	source, store        git
}

func Open(ctx context.Context, dir, base string) (s *Session, err error) {
	abs, err := filepath.Abs(dir)
	if err != nil {
		return nil, err
	}
	root, err := newGit(abs).text(ctx, "rev-parse", "--show-toplevel")
	if err != nil {
		return nil, fmt.Errorf("open Git working tree: %w", err)
	}
	root = filepath.Clean(root)
	src := newGit(root)
	// Respect the developer's global excludes on source listings. Private
	// object writes still use a separate store without user configuration.
	env := src.env[:0]
	for _, entry := range src.env {
		if !strings.HasPrefix(entry, "GIT_CONFIG_GLOBAL=") {
			env = append(env, entry)
		}
	}
	src.env = env
	fileMode, err := src.text(ctx, "config", "--type=bool", "--default=true", "--get", "core.filemode")
	if err != nil {
		return nil, err
	}
	autoCRLF, err := src.text(ctx, "config", "--default=false", "--get", "core.autocrlf")
	if err != nil {
		return nil, err
	}
	commit, err := src.resolve(ctx, base)
	if err != nil {
		return nil, fmt.Errorf("resolve base (a commit is required): %w", err)
	}
	tree, err := src.text(ctx, "rev-parse", "--verify", commit+"^{tree}")
	if err != nil {
		return nil, err
	}
	objects, err := src.text(ctx, "rev-parse", "--path-format=absolute", "--git-path", "objects")
	if err != nil {
		return nil, err
	}
	format, err := src.text(ctx, "rev-parse", "--show-object-format")
	if err != nil {
		return nil, err
	}
	if format != "sha1" && format != "sha256" {
		return nil, fmt.Errorf("unsupported object format %q", format)
	}
	tmpdir, err := filepath.EvalSymlinks(os.TempDir())
	if err != nil {
		return nil, err
	}
	if rel, e := filepath.Rel(root, tmpdir); e == nil && filepath.IsLocal(rel) {
		return nil, errors.New("choose a system temp directory outside the source repository")
	}
	tmp, err := os.MkdirTemp(tmpdir, "bh-")
	if err != nil {
		return nil, err
	}
	defer func() {
		if err != nil {
			_ = os.RemoveAll(tmp)
		}
	}()
	store := newGit(tmp)
	if err = store.run(ctx, nil, nil, "init", "-q", "--bare", "--template=", "--object-format="+format, "objects.git"); err != nil {
		return nil, err
	}
	store = store.with("GIT_DIR="+filepath.Join(tmp, "objects.git"),
		"GIT_ALTERNATE_OBJECT_DIRECTORIES="+strconv.Quote(filepath.ToSlash(objects)))
	return &Session{fileMode: fileMode == "true", autoCRLF: autoCRLF, Root: root, Base: commit, BaseTree: tree, baseRef: base, tmp: tmp, source: src, store: store}, nil
}

func (s *Session) Close() error { return os.RemoveAll(s.tmp) }

func (s *Session) BaseCurrent(ctx context.Context) (bool, error) {
	actual, err := s.source.resolve(ctx, s.baseRef)
	return actual == s.Base, err
}

// Dir creates an empty private directory scoped to this session.
func (s *Session) Dir() (string, error) { return os.MkdirTemp(s.tmp, "job-") }
