// Package stream provides fixed-space process output capture and terminal-safe rendering.
package stream

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"hash"
	"strings"
	"unicode"
)

// Tail holds the last N bytes, even for a single very large write or an unterminated
// line. A single writer owns each stream. Read it only after the process has exited.
type Tail struct {
	buf    []byte
	pos    int
	count  int64
	digest hash.Hash
}

func New(n int) *Tail { return &Tail{buf: make([]byte, n), digest: sha256.New()} }
func (t *Tail) Write(p []byte) (int, error) {
	n := len(p)
	t.count += int64(n)
	t.digest.Write(p)
	if len(t.buf) == 0 {
		return n, nil
	}
	if len(p) >= len(t.buf) {
		copy(t.buf, p[len(p)-len(t.buf):])
		t.pos = 0
		return n, nil
	}
	k := copy(t.buf[t.pos:], p)
	copy(t.buf, p[k:])
	t.pos = (t.pos + n) % len(t.buf)
	return n, nil
}

type Summary struct {
	Bytes     int64  `json:"bytes"`
	SHA256    string `json:"sha256"`
	Tail      string `json:"tail,omitempty"`
	Truncated bool   `json:"truncated,omitempty"`
}

func (t *Tail) Summary() Summary {
	s := Summary{Bytes: t.count, SHA256: fmt.Sprintf("%x", t.digest.Sum(nil)), Truncated: t.count > int64(len(t.buf))}
	if t.count < int64(len(t.buf)) {
		s.Tail = string(t.buf[:t.pos])
	} else {
		s.Tail = string(t.buf[t.pos:]) + string(t.buf[:t.pos])
	}
	s.Tail = strings.ToValidUTF8(s.Tail, "�")
	return s
}

// Limit returns an error instead of silently interpreting a truncated protocol message.
type Limit struct {
	buf bytes.Buffer
	Max int
}

func (b *Limit) Write(p []byte) (int, error) {
	if len(p) > b.Max-b.Len() {
		return 0, fmt.Errorf("output exceeds %d bytes", b.Max)
	}
	return b.buf.Write(p)
}

// Clean preserves log lines while removing escape sequences' control bytes,
// including carriage returns and Unicode direction overrides.
func Clean(s string) string {
	return strings.Map(func(r rune) rune {
		if r == '\n' || r == '\t' || unicode.IsPrint(r) {
			return r
		}
		return '�'
	}, s)
}
func Line(s string) string { return strings.NewReplacer("\n", "\\n", "\t", "\\t").Replace(Clean(s)) }

func (b *Limit) Len() int      { return b.buf.Len() }
func (b *Limit) Bytes() []byte { return b.buf.Bytes() }
