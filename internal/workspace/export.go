package workspace

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"

	"bolt.local/bh/internal/history"
)

type Artifact struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
	Bytes  int64  `json:"bytes"`
}

func (s *Session) Destination(name string) (string, error) {
	if name == "" {
		return "", errors.New("provide --out for a new patch file outside the repository")
	}
	dest, err := history.Outside(s.Root, name)
	if err != nil {
		return "", err
	}
	if _, err = os.Lstat(name); err == nil {
		return "", fmt.Errorf("refusing to overwrite %q", name)
	} else if !os.IsNotExist(err) {
		return "", err
	}
	if st, err := os.Stat(filepath.Dir(dest)); err != nil || !st.IsDir() {
		return "", errors.New("output directory must already exist")
	}
	return dest, nil
}

// Export round-trips the exact bytes through a fresh index before publishing
// them with a no-replace hard link. A concurrent creator wins over Bolt.
func (s *Session) Export(ctx context.Context, tree, name string) (*Artifact, error) {
	dest, err := s.Destination(name)
	if err != nil {
		return nil, err
	}
	f, err := os.CreateTemp(filepath.Dir(dest), ".bh-patch-*")
	if err != nil {
		return nil, err
	}
	defer os.Remove(f.Name())
	defer f.Close()
	digest := sha256.New()
	if err = s.Patch(ctx, s.BaseTree, tree, io.MultiWriter(f, digest)); err != nil {
		return nil, err
	}
	n, err := f.Seek(0, io.SeekCurrent)
	if err != nil {
		return nil, err
	}
	if _, err = f.Seek(0, io.SeekStart); err != nil {
		return nil, err
	}
	applied, err := s.Apply(ctx, s.BaseTree, f)
	if err != nil {
		return nil, fmt.Errorf("round-trip exported patch: %w", err)
	}
	if applied != tree {
		return nil, errors.New("exported patch differs from the verified tree")
	}
	if err = f.Sync(); err != nil {
		return nil, err
	}
	if err = f.Close(); err != nil {
		return nil, err
	}
	current, err := s.BaseCurrent(ctx)
	if err != nil {
		return nil, err
	}
	if !current {
		return nil, errors.New("baseline moved before export; no patch published")
	}
	if err = os.Link(f.Name(), dest); err != nil {
		return nil, fmt.Errorf("publish patch (requires a filesystem supporting hard links): %w", err)
	}
	return &Artifact{Path: dest, Bytes: n, SHA256: fmt.Sprintf("%x", digest.Sum(nil))}, nil
}
