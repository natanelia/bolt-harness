package verify

import (
	"context"
	"crypto/sha256"
	"fmt"
	"hash"
	"runtime"
	"slices"
	"time"

	"bolt.local/bh/internal/history"
	"bolt.local/bh/internal/runner"
	"bolt.local/bh/internal/workspace"
)

// cacheKeys hashes the names, modes and object IDs of *all* matched inputs,
// including newly added files. Missing inputs never produce reusable evidence.
// Toolchain changes that aren't declared as inputs are why this is restricted
// to quick feedback and has a short lifetime.
func cacheKeys(ctx context.Context, s *workspace.Session, tree string, checks []Check, o Options) (map[string]string, error) {
	keys := map[string]string{}
	type digest struct {
		check   Check
		hash    hash.Hash
		matched bool
	}
	var ds []*digest
	env := runner.Environment("", o.PassEnv)
	slices.Sort(env)
	for _, c := range checks {
		if c.Kind != "quick" || len(c.Inputs) == 0 {
			continue
		}
		h := sha256.New()
		fmt.Fprintln(h, "bh-quick-v1", runtime.GOOS, runtime.GOARCH, s.Root, Fingerprint(c), Fingerprint(env), c.timeout(o.Timeout))
		ds = append(ds, &digest{check: c, hash: h})
	}
	if len(ds) == 0 {
		return keys, nil
	}
	err := s.Walk(ctx, tree, func(name, entry string) {
		for _, d := range ds {
			if matches(d.check.Inputs, name) {
				d.matched = true
				fmt.Fprint(d.hash, entry, "\x00")
			}
		}
	})
	if err != nil {
		return nil, err
	}
	for _, d := range ds {
		if d.matched {
			keys[d.check.Name] = fmt.Sprintf("%x", d.hash.Sum(nil))
		}
	}
	return keys, nil
}

func (r Report) record(previous history.Record, keys map[string]string) history.Record {
	now := time.Now().UTC()
	record := history.Record{Version: 1, ID: history.NewID(now), Time: now, Base: r.Base, Tree: r.Tree, Plan: r.PlanID, Status: r.Status, Files: len(r.Changes), DurationMS: r.DurationMS, Quick: map[string]history.Credit{}}
	for _, check := range r.Checks {
		if check.Status == "pass" {
			record.Passed++
		}
		if check.Status == "reused" {
			record.Reused++
		}
		if r.Status == "stale" || r.Status == "error" || r.Status == "cancelled" || keys[check.Name] == "" {
			continue
		}
		switch check.Status {
		case "pass":
			record.Quick[check.Name] = history.Credit{Key: keys[check.Name], At: now}
		case "reused":
			credit := previous.Quick[check.Name]
			credit.Uses++
			record.Quick[check.Name] = credit
		}
	}
	return record
}
