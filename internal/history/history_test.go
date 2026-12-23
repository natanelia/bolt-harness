package history

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestHistory(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 5; i++ {
		now := time.Unix(int64(i), 0)
		r := Record{Version: 1, ID: NewID(now), Files: i}
		if err := s.Save(r); err != nil {
			t.Fatal(err)
		}
	}
	r, err := s.Latest()
	if err != nil || r.Files != 4 {
		t.Fatal(r, err)
	}
	recent, err := s.Recent(2)
	if err != nil || len(recent) != 2 || recent[0].Files != 4 || recent[1].Files != 3 {
		t.Fatal(recent, err)
	}
	if err := os.WriteFile(filepath.Join(dir, "latest.json"), []byte("bad"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Latest(); err == nil {
		t.Fatal("accepted corrupt checkpoint")
	}
}
func TestCreditExpires(t *testing.T) {
	now := time.Now()
	c := Credit{At: now, Key: "abc"}
	if c.Valid("abc", now.Add(24*time.Hour)) || c.Valid("abc", now.Add(-time.Second)) || c.Valid("xyz", now) || !c.Valid("abc", now) {
		t.Fatal("invalid expiry")
	}
	c.Uses = 8
	if c.Valid("abc", now) {
		t.Fatal("reuse should be capped")
	}
}
func TestOutside(t *testing.T) {
	dir := t.TempDir()
	if _, err := Outside(dir, filepath.Join(dir, "new", "internal")); err == nil {
		t.Fatal("accepted nested directory")
	}
	if _, err := Outside(dir, t.TempDir()); err != nil {
		t.Fatal(err)
	}
}

func BenchmarkResume5000(b *testing.B) {
	s, err := Open(b.TempDir())
	if err != nil {
		b.Fatal(err)
	}
	// One immutable receipt per run plus latest.json, exactly as in Save.
	for i := 0; i < 5000; i++ {
		r := Record{Version: 1, ID: NewID(time.Unix(int64(i), 0)), Files: i, Quick: map[string]Credit{"unit": {Key: "input"}}}
		if err := s.Save(r); err != nil {
			b.Fatal(err)
		}
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		r, err := s.Latest()
		if err != nil || r.Files != 4999 {
			b.Fatal(err)
		}
	}
}
