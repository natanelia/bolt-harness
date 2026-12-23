// Package history persists compact evidence without command lines, tool logs
// or source files. A single checkpoint makes the normal resume path O(1).
package history

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

type Record struct {
	Version    int               `json:"version"`
	ID         string            `json:"id"`
	Time       time.Time         `json:"time"`
	Base       string            `json:"base"`
	Tree       string            `json:"tree"`
	Plan       string            `json:"plan"`
	Status     string            `json:"status"`
	Files      int               `json:"files"`
	DurationMS int64             `json:"duration_ms"`
	Passed     int               `json:"passed"`
	Reused     int               `json:"reused"`
	Quick      map[string]Credit `json:"quick,omitempty"`
}
type Credit struct {
	Key  string    `json:"key"`
	At   time.Time `json:"at"`
	Uses int       `json:"uses"`
}

// Valid credits expire after a day or eight reuses, whichever happens first.
// Replaying a cached result never renews its age.
func (c Credit) Valid(key string, now time.Time) bool {
	age := now.Sub(c.At)
	return key != "" && key == c.Key && age >= 0 && age < 24*time.Hour && c.Uses >= 0 && c.Uses < 8
}

func NewID(now time.Time) string {
	var nonce [8]byte
	rand.Read(nonce[:])
	return now.UTC().Format("20060102T150405.000000000Z") + "-" + hex.EncodeToString(nonce[:])
}

// Outside avoids creating Bolt state or output in a checkout it is verifying,
// including through an existing directory symlink.
func Outside(root, dir string) (string, error) {
	abs, err := filepath.Abs(dir)
	if err != nil {
		return "", err
	}
	root, err = filepath.EvalSymlinks(root)
	if err != nil {
		return "", err
	}
	ancestor := abs
	for {
		if _, err = os.Lstat(ancestor); err == nil {
			break
		}
		if !os.IsNotExist(err) || ancestor == filepath.Dir(ancestor) {
			return "", err
		}
		ancestor = filepath.Dir(ancestor)
	}
	resolved, err := filepath.EvalSymlinks(ancestor)
	if err != nil {
		return "", err
	}
	suffix, err := filepath.Rel(ancestor, abs)
	if err != nil {
		return "", err
	}
	dest := filepath.Join(resolved, suffix)
	if rel, err := filepath.Rel(root, dest); err == nil && filepath.IsLocal(rel) {
		return "", fmt.Errorf("choose a location outside %s", root)
	}
	return dest, nil
}

type Store struct{ dir string }

func Open(dir string) (Store, error) {
	if err := os.MkdirAll(dir, 0700); err != nil {
		return Store{}, err
	}
	return Store{dir}, nil
}

func (s Store) read(name string) (Record, error) {
	var r Record
	f, err := os.OpenInRoot(s.dir, name)
	if err != nil {
		return r, err
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, 1<<20))
	if err != nil {
		return r, err
	}
	if err = json.Unmarshal(b, &r); err != nil || r.Version != 1 || r.ID == "" {
		return Record{}, errors.New("invalid history record")
	}
	return r, nil
}

func (s Store) Latest() (Record, error) { return s.read("latest.json") }

func (s Store) Save(r Record) error {
	if !filepath.IsLocal(r.ID) || filepath.Base(r.ID) != r.ID || r.ID == "" {
		return errors.New("invalid record ID")
	}
	b, err := json.Marshal(r)
	if err != nil {
		return err
	}
	if err = s.atomic("run-"+r.ID+".json", b); err != nil {
		return err
	}
	return s.atomic("latest.json", b)
}

func (s Store) atomic(name string, b []byte) error {
	f, err := os.CreateTemp(s.dir, ".write-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(b)
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(f.Name(), filepath.Join(s.dir, name))
}

func (s Store) Recent(limit int) ([]Record, error) {
	if limit == 1 {
		if last, err := s.Latest(); err == nil {
			return []Record{last}, nil
		}
	}
	entries, err := os.ReadDir(s.dir)
	if err != nil {
		return nil, err
	}
	slices.Reverse(entries)
	records := []Record{}
	for _, e := range entries {
		if len(records) == limit {
			break
		}
		if !e.Type().IsRegular() || !strings.HasPrefix(e.Name(), "run-") || !strings.HasSuffix(e.Name(), ".json") {
			continue
		}
		r, err := s.read(e.Name())
		if err != nil {
			return nil, fmt.Errorf("%s: %w", e.Name(), err)
		}
		records = append(records, r)
	}
	return records, nil
}
