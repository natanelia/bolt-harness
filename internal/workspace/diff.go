package workspace

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"slices"
	"strconv"
	"strings"

	"bolt.local/bh/internal/stream"
)

type Change struct {
	Path    string `json:"path"`
	Kind    string `json:"kind"`
	Added   int    `json:"added"`
	Deleted int    `json:"deleted"`
	Binary  bool   `json:"binary,omitempty"`
	Before  string `json:"before,omitempty"`
	After   string `json:"after,omitempty"`
	OldMode string `json:"old_mode,omitempty"`
	NewMode string `json:"new_mode,omitempty"`
}

func diffArgs(flags []string, base, tree string) []string {
	args := []string{"diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color"}
	args = append(args, flags...)
	return append(args, base, tree, "--")
}

func (s *Session) Changes(ctx context.Context, base, tree string) ([]Change, error) {
	changes := make([]Change, 0)
	var current *Change
	count := 0
	err := s.store.records(ctx, func(line string) error {
		if current != nil {
			if err := validName(line); err != nil {
				return err
			}
			current.Path = line
			changes = append(changes, *current)
			current = nil
			return nil
		}
		if strings.HasPrefix(line, ":") {
			fields := strings.Fields(line[1:])
			if len(fields) != 5 {
				return errors.New("malformed diff record")
			}
			current = &Change{OldMode: fields[0], NewMode: fields[1], Before: fields[2], After: fields[3], Kind: fields[4]}
			return nil
		}
		a, d, ok := strings.Cut(line, "\t")
		b, name, ok2 := strings.Cut(d, "\t")
		if !ok || !ok2 || count >= len(changes) || changes[count].Path != name {
			return errors.New("Git diff statistics out of order")
		}
		c := &changes[count]
		count++
		if a == "-" && b == "-" {
			c.Binary = true
			return nil
		}
		var err error
		if c.Added, err = strconv.Atoi(a); err != nil {
			return err
		}
		if c.Deleted, err = strconv.Atoi(b); err != nil {
			return err
		}
		return nil
	}, diffArgs([]string{"--raw", "--no-abbrev", "--numstat", "-z"}, base, tree)...)
	if err != nil {
		return nil, err
	}
	if current != nil || count != len(changes) {
		return nil, errors.New("incomplete diff statistics")
	}
	return changes, nil
}

// Hygiene reports Git's whitespace and conflict-marker checks separately
// from infrastructure errors. An invalid diff produces exit code 2.
func (s *Session) Hygiene(ctx context.Context, base, tree string) (string, error) {
	tail := stream.New(8192)
	err := s.store.run(ctx, nil, tail, diffArgs([]string{"--check"}, base, tree)...)
	if err == nil {
		return "", nil
	}
	var exit *exec.ExitError
	if errors.As(err, &exit) && exit.ExitCode() == 2 {
		msg := strings.TrimSpace(tail.Summary().Tail)
		if msg == "" {
			msg = "diff check failed"
		}
		return msg, nil
	}
	return "", err
}

func (s *Session) Patch(ctx context.Context, base, tree string, w io.Writer) error {
	return s.store.run(ctx, nil, w, diffArgs([]string{"--binary", "--full-index", "--src-prefix=a/", "--dst-prefix=b/"}, base, tree)...)
}

// Blob refuses oversize files instead of allocating up to a repository's size.
func (s *Session) Blob(ctx context.Context, oid string, limit int) ([]byte, error) {
	buf := &stream.Limit{Max: limit}
	if err := s.store.run(ctx, nil, buf, "cat-file", "blob", oid); err != nil {
		return nil, fmt.Errorf("read blob: %w", err)
	}
	return buf.Bytes(), nil
}

// Walk passes Git's exact mode, object ID and name to a caller in tree order.
func (s *Session) Walk(ctx context.Context, tree string, visit func(name, entry string)) error {
	return s.store.records(ctx, func(line string) error {
		_, name, ok := strings.Cut(line, "\t")
		if !ok {
			return errors.New("malformed tree entry")
		}
		visit(name, line)
		return nil
	}, "ls-tree", "-r", "-z", tree)
}

// Subset reconstructs an exact subset of changes from existing Git objects.
// Deletions are applied first to support file/directory type changes. A
// conflicting subset is rejected instead of silently removing another path.
func (s *Session) Subset(ctx context.Context, base string, changes []Change) (string, error) {
	dir, err := s.Dir()
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(dir)
	g := s.privateIndex(dir)
	if err := g.run(ctx, nil, nil, "read-tree", base); err != nil {
		return "", err
	}
	entries, err := os.CreateTemp(dir, "entries-")
	if err != nil {
		return "", err
	}
	defer entries.Close()
	for _, deletions := range []bool{true, false} {
		for _, c := range changes {
			if (c.Kind == "D") != deletions {
				continue
			}
			if err := validName(c.Path); err != nil {
				return "", err
			}
			if _, err := fmt.Fprintf(entries, "%s %s\t%s\x00", c.NewMode, c.After, c.Path); err != nil {
				return "", err
			}
		}
	}
	if _, err = entries.Seek(0, 0); err != nil {
		return "", err
	}
	if err = g.run(ctx, entries, nil, "update-index", "-z", "--index-info"); err != nil {
		return "", err
	}
	tree, err := g.text(ctx, "write-tree")
	if err != nil {
		return "", err
	}
	actual, err := s.Changes(ctx, base, tree)
	if err != nil {
		return "", err
	}
	if !slices.Equal(changes, actual) {
		return "", errors.New("subset would change additional paths")
	}
	return tree, nil
}
