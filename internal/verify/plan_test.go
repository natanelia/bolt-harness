package verify

import (
	"context"
	"strings"
	"sync"
	"testing"
	"time"

	"bolt.local/bh/internal/workspace"
)

func TestMatch(t *testing.T) {
	for _, tc := range []struct {
		p, n string
		want bool
	}{
		{"**/*.go", "main.go", true}, {"**/*.go", "a/b/go.mod", false}, {"**/*.go", "a/b/main.go", true}, {"*.go", "a/main.go", false}, {"src/**", "src/pkg/foo.go", true}, {"src/**/t[0-2].js", "src/t1.js", true}, {"a/**/b/**/c", "a/x/b/x/b/c", true}, {"a/**/b/c", "a/x/b/x/b/c", true}, {"foo/*", "foo/x/y", false},
	} {
		if got := Match(tc.p, tc.n); got != tc.want {
			t.Errorf("%q %q got %v", tc.p, tc.n, got)
		}
	}
}
func TestStrictPlan(t *testing.T) {
	o := Options{Jobs: 4, BudgetMiB: 512, Timeout: time.Minute, TailBytes: 4096}
	good := `{"version":1,"checks":[{"name":"test","kind":"final","argv":["true"]}]}`
	for _, bad := range []string{
		good + "{}", strings.Replace(good, `"version"`, `"version":2,"version"`, 1), strings.Replace(good, `"kind"`, `"kInd"`, 1),
		strings.Replace(good, `"kind"`, `"typo"`, 1), strings.Replace(good, `"kind"`, `"paths":["*"],"kind"`, 1),
		strings.Replace(good, "final", "witness", 1), strings.Replace(good, `["true"]`, `[]`, 1), strings.Replace(good, `"argv"`, `"memory_mib":513,"argv"`, 1),
	} {
		var p Plan
		if err := Decode(strings.NewReader(bad), &p); err == nil && p.Validate(o) == nil {
			t.Fatalf("accepted %s", bad)
		}
	}
	var p Plan
	if err := Decode(strings.NewReader(good), &p); err != nil {
		t.Fatal(err)
	}
	if err := p.Validate(o); err != nil {
		t.Fatal(err)
	}
}
func TestSchedule(t *testing.T) {
	var mu sync.Mutex
	checks := []Check{{MemoryMiB: 256}, {MemoryMiB: 512}, {MemoryMiB: 256}, {MemoryMiB: 129}, {MemoryMiB: 400}}
	used, running, ran := 0, 0, 0
	schedule(context.Background(), 2, 512, checks, func(i int) {
		mu.Lock()
		used += checks[i].weight()
		running++
		ran++
		if used > 512 || running > 2 {
			t.Error("budget exceeded")
		}
		mu.Unlock()
		time.Sleep(time.Millisecond)
		mu.Lock()
		used -= checks[i].weight()
		running--
		mu.Unlock()
	})
	if ran != len(checks) || running != 0 || used != 0 {
		t.Fatal(ran, running, used)
	}
}
func TestPolicy(t *testing.T) {
	p := Policy{Allow: []string{"src/**"}, Protect: []string{"**/*_test.go"}, MaxFiles: 1, MaxLines: 3, NoBinary: true, NoDelete: true}
	v := p.violations([]workspace.Change{{Path: "src/app.go", Added: 4}, {Path: "other"}, {Path: "src/app_test.go"}, {Path: "src/icon", Binary: true}, {Path: "src/a", Kind: "D"}})
	if len(v) != 6 {
		t.Error(v)
	}
}
