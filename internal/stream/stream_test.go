package stream

import (
	"crypto/sha256"
	"fmt"
	"io"
	"strings"
	"testing"
)

func TestTail(t *testing.T) {
	for n := 0; n < 31; n++ {
		b := New(n)
		want := ""
		for _, part := range []string{"ab", "", "cdef", "123456789012345678901234567890", "123", "abc", "123456789"} {
			if got, err := io.WriteString(b, part); got != len(part) || err != nil {
				t.Fatal(got, err)
			}
			want += part
			s := b.Summary()
			if s.Tail != want[max(0, len(want)-n):] || s.Truncated != (len(want) > n) || s.Bytes != int64(len(want)) || s.SHA256 != fmt.Sprintf("%x", sha256.Sum256([]byte(want))) {
				t.Fatalf("%d %s %+v", n, want, s)
			}
		}
	}
}
func TestSafeLine(t *testing.T) {
	if got := Line("a\n\tb\r\x1b[2J\u202eこんにちは"); got != "a\\n\\tb��[2J�こんにちは" {
		t.Fatal(got)
	}
}
func TestLimit(t *testing.T) {
	b := &Limit{Max: 8}
	if _, err := io.Copy(b, strings.NewReader("123456789")); err == nil {
		t.Fatal("accepted oversize message")
	}
}
func BenchmarkFlood(b *testing.B) {
	p := make([]byte, 32<<10)
	b.ReportAllocs()
	b.SetBytes(int64(len(p)))
	t := New(8192)
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		t.Write(p)
	}
}
