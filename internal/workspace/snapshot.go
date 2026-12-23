package workspace

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"runtime"
	"strings"
	"unicode/utf8"
)

type Input struct {
	Mode        string
	Rev         string
	TrackedOnly bool
}

// Snapshot captures a live source. Explicit patches are supplied to Apply.
func (s *Session) Snapshot(ctx context.Context, in Input) (string, error) {
	switch in.Mode {
	case "worktree":
		return s.working(ctx, in.TrackedOnly)
	case "staged":
		return s.staged(ctx)
	case "revision":
		commit, err := s.source.resolve(ctx, in.Rev)
		if err != nil {
			return "", err
		}
		return s.store.text(ctx, "rev-parse", "--verify", commit+"^{tree}")
	default:
		return "", fmt.Errorf("unknown input %q", in.Mode)
	}
}

// privateIndex keeps concurrent checkouts and edits independent.
func (s *Session) privateIndex(dir string) git {
	g := s.store.with("GIT_INDEX_FILE=" + filepath.Join(dir, "index"))
	return g
}

func (s *Session) staged(ctx context.Context) (string, error) {
	dir, err := s.Dir()
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(dir)
	g := s.privateIndex(dir)
	if err = s.loadIndex(ctx, dir, g); err != nil {
		return "", err
	}
	return g.text(ctx, "write-tree")
}

func (s *Session) loadIndex(ctx context.Context, dir string, g git) error {
	entries, err := os.Create(filepath.Join(dir, "entries"))
	if err != nil {
		return err
	}
	defer entries.Close()
	if err := s.source.run(ctx, nil, entries, "ls-files", "-s", "-z"); err != nil {
		return err
	}
	if _, err := entries.Seek(0, 0); err != nil {
		return err
	}
	if err := g.run(ctx, entries, nil, "update-index", "-z", "--index-info"); err != nil {
		return err
	}
	return nil
}

func validName(name string) error {
	if !utf8.ValidString(name) || !filepath.IsLocal(name) || strings.Contains(name, "\\") || path.Clean(name) != name || name == "." {
		return fmt.Errorf("nonportable Git path %q", name)
	}
	for _, part := range strings.Split(name, "/") {
		if strings.EqualFold(part, ".git") {
			return fmt.Errorf("reserved Git path %q", name)
		}
	}
	return nil
}

func validLink(name, target string) error {
	target = filepath.ToSlash(target)
	if target == "" || strings.ContainsAny(target, "\\:") || path.IsAbs(target) || !filepath.IsLocal(path.Join(path.Dir(name), target)) {
		return fmt.Errorf("symlink %q points outside the snapshot", name)
	}
	return nil
}

// working uses Git to hash each selected file directly into a private object
// store. The worktree is read-only to update-index. No project Git filters,
// hooks or index writes are involved. The listing is NUL-delimited on disk.
func (s *Session) working(ctx context.Context, trackedOnly bool) (string, error) {
	dir, err := s.Dir()
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(dir)
	src, err := os.OpenRoot(s.Root)
	if err != nil {
		return "", err
	}
	defer src.Close()
	list, err := os.Create(filepath.Join(dir, "names"))
	if err != nil {
		return "", err
	}
	defer list.Close()
	writer := bufio.NewWriterSize(list, 32<<10)
	args := []string{"ls-files", "-t", "--stage", "--cached", "-z"}
	if !trackedOnly {
		args = append(args, "--others", "--exclude-standard")
	}
	err = s.source.records(ctx, func(record string) error {
		if len(record) < 3 {
			return errors.New("malformed Git listing")
		}
		name := record[2:]
		switch record[0] {
		case 'M':
			return fmt.Errorf("unresolved merge at %q", name)
		case 'S':
			return fmt.Errorf("sparse checkout at %q: use --staged, --rev or --patch", name)
		case 'H':
			var meta string
			var ok bool
			meta, name, ok = strings.Cut(name, "\t")
			if !ok {
				return errors.New("malformed Git stage record")
			}
			if strings.HasPrefix(meta, "160000 ") {
				return fmt.Errorf("submodule %q needs an explicit checkout policy", name)
			}
			if runtime.GOOS == "windows" && strings.HasPrefix(meta, "120000 ") {
				return fmt.Errorf("Windows snapshots do not emulate symlinks (%q)", name)
			}
		case '?':
		default:
			return fmt.Errorf("unsupported index entry %q", record)
		}
		if err := validName(name); err != nil {
			return err
		}
		info, err := src.Lstat(name)
		if errors.Is(err, os.ErrNotExist) {
			_, err = writer.WriteString(name + "\x00")
			return err
		}
		if err != nil {
			return err
		}
		if info.IsDir() {
			return fmt.Errorf("nested repository or file replaced by directory at %q: stage the change or use --patch", name)
		}
		if info.Mode()&os.ModeSymlink != 0 {
			link, err := src.Readlink(name)
			if err != nil {
				return err
			}
			if err = validLink(name, link); err != nil {
				return err
			}
		} else if !info.Mode().IsRegular() {
			return fmt.Errorf("unsupported special file %q", name)
		}
		_, err = writer.WriteString(name + "\x00")
		return err
	}, args...)
	if err != nil {
		return "", err
	}
	if err = writer.Flush(); err != nil {
		return "", err
	}
	if _, err = list.Seek(0, 0); err != nil {
		return "", err
	}
	g := s.privateIndex(dir).with("GIT_WORK_TREE=" + s.Root)
	g.dir = s.Root
	if !s.fileMode {
		// Retain staged executable bits on filesystems without a POSIX mode.
		if err = s.loadIndex(ctx, dir, g); err != nil {
			return "", err
		}
	}
	if err = g.run(ctx, list, nil, "-c", "core.autocrlf="+s.autoCRLF, "-c", fmt.Sprintf("core.filemode=%t", s.fileMode), "update-index", "--add", "--remove", "-z", "--stdin"); err != nil {
		return "", err
	}
	return g.text(ctx, "write-tree")
}

// Capture records a generated directory, including any new files. The caller
// supplies a directory that it created and controls, never the live checkout.
func (s *Session) Capture(ctx context.Context, files, base string) (string, error) {
	rel, err := filepath.Rel(s.tmp, files)
	if err != nil || !filepath.IsLocal(rel) || rel == "." {
		return "", errors.New("capture needs a private workspace")
	}
	dir, err := s.Dir()
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(dir)
	return s.indexFiles(ctx, dir, files, base)
}

func (s *Session) indexFiles(ctx context.Context, dir, files, base string) (string, error) {
	g := s.privateIndex(dir).with("GIT_WORK_TREE=" + files)
	g.dir = files
	if err := g.run(ctx, nil, nil, "read-tree", base); err != nil {
		return "", err
	}
	args := []string{"add", "-A", "-f", "--", "."}
	if runtime.GOOS == "windows" {
		args = append([]string{"-c", "core.fileMode=false", "-c", "core.autocrlf=true"}, args...)
	}
	if err := g.run(ctx, nil, nil, args...); err != nil {
		return "", err
	}
	return g.text(ctx, "write-tree")
}

// Apply only updates an ephemeral index. No hunk can touch a live file.
func (s *Session) Apply(ctx context.Context, base string, patch io.Reader) (string, error) {
	dir, err := s.Dir()
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(dir)
	g := s.privateIndex(dir)
	if err := g.run(ctx, nil, nil, "read-tree", base); err != nil {
		return "", err
	}
	if err := g.run(ctx, patch, nil, "apply", "--cached", "--whitespace=nowarn", "-"); err != nil {
		return "", err
	}
	return g.text(ctx, "write-tree")
}

// Inspect enforces the file types the runner can faithfully materialize.
func (s *Session) Inspect(ctx context.Context, tree string) ([]string, error) {
	var links []string
	err := s.store.records(ctx, func(line string) error {
		meta, name, ok := strings.Cut(line, "\t")
		if !ok {
			return errors.New("malformed tree")
		}
		if err := validName(name); err != nil {
			return err
		}
		mode, _, _ := strings.Cut(meta, " ")
		switch mode {
		case "100644", "100755":
		case "120000":
			if runtime.GOOS == "windows" {
				return fmt.Errorf("Windows snapshots do not emulate symlinks (%q)", name)
			}
			links = append(links, name)
		case "160000":
			return fmt.Errorf("submodule %q needs an explicit checkout policy", name)
		default:
			return fmt.Errorf("unsupported mode %s for %q", mode, name)
		}
		return nil
	}, "ls-tree", "-r", "-z", tree)
	return links, err
}

// Checkout creates a fresh directory without .git or a link back to the
// original repository. Cleanup also removes the auxiliary private index.
func (s *Session) Checkout(ctx context.Context, tree string) (string, func(), error) {
	links, err := s.Inspect(ctx, tree)
	if err != nil {
		return "", nil, err
	}
	dir, err := s.Dir()
	if err != nil {
		return "", nil, err
	}
	cleanup := func() { _ = os.RemoveAll(dir) }
	files := filepath.Join(dir, "files")
	if err = os.Mkdir(files, 0700); err != nil {
		cleanup()
		return "", nil, err
	}
	g := s.privateIndex(dir).with("GIT_WORK_TREE=" + files)
	g.dir = files
	if err = g.run(ctx, nil, nil, "read-tree", tree); err == nil {
		err = g.run(ctx, nil, nil, "checkout-index", "-a")
	}
	if err == nil && len(links) > 0 {
		err = checkLinks(files, links)
	}
	if err != nil {
		cleanup()
		return "", nil, err
	}
	return files, cleanup, nil
}

func checkLinks(dir string, links []string) error {
	root, err := os.OpenRoot(dir)
	if err != nil {
		return err
	}
	defer root.Close()
	for _, name := range links {
		target, err := root.Readlink(name)
		if err != nil {
			return err
		}
		if err = validLink(name, target); err != nil {
			return err
		}
		if _, err = root.Stat(name); err != nil {
			return fmt.Errorf("cannot safely resolve symlink %q: %w", name, err)
		}
	}
	return nil
}
