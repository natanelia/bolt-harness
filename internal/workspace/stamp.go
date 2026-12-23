package workspace

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"strings"
)

// Stamp is a cheap wake-up hint, never verification evidence. A full snapshot
// is still taken before and after each run, plus periodic full refreshes.
func (s *Session) Stamp(ctx context.Context, trackedOnly bool) (string, error) {
	base, err := s.source.resolve(ctx, s.baseRef)
	if err != nil {
		return "", err
	}
	root, err := os.OpenRoot(s.Root)
	if err != nil {
		return "", err
	}
	defer root.Close()
	h := sha256.New()
	fmt.Fprintln(h, base)
	args := []string{"ls-files", "--cached", "-t", "-z", "--stage"}
	if !trackedOnly {
		args = append(args, "--others", "--exclude-standard")
	}
	err = s.source.records(ctx, func(line string) error {
		if len(line) < 3 {
			return errors.New("malformed Git listing")
		}
		name := line[2:]
		if line[0] != '?' {
			_, name, _ = strings.Cut(name, "\t")
		}
		if err := validName(name); err != nil {
			return err
		}
		fmt.Fprint(h, line, "\x00")
		st, err := root.Lstat(name)
		if os.IsNotExist(err) {
			fmt.Fprintln(h, "absent")
			return nil
		}
		if err != nil {
			return err
		}
		fmt.Fprintln(h, st.Size(), st.ModTime().UnixNano(), uint32(st.Mode()))
		return nil
	}, args...)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("%x", h.Sum(nil)), nil
}
