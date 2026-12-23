package verify

import (
	"context"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"time"

	"bolt.local/bh/internal/history"
	"bolt.local/bh/internal/runner"
	"bolt.local/bh/internal/workspace"
)

type Result struct {
	Name      string         `json:"name"`
	Kind      string         `json:"kind"`
	Status    string         `json:"status"`
	Reason    string         `json:"reason,omitempty"`
	Candidate *runner.Result `json:"candidate,omitempty"`
	Baseline  *runner.Result `json:"baseline,omitempty"`
}

type Report struct {
	Patch      *workspace.Artifact `json:"patch,omitempty"`
	Violations []string            `json:"violations,omitempty"`
	Version    int                 `json:"version"`
	Mode       string              `json:"mode"`
	Base       string              `json:"base"`
	BaseTree   string              `json:"base_tree"`
	Tree       string              `json:"tree"`
	PlanID     string              `json:"plan_id"`
	Status     string              `json:"status"`
	DurationMS int64               `json:"duration_ms"`
	Changes    []workspace.Change  `json:"changes"`
	Hygiene    string              `json:"hygiene,omitempty"`
	Checks     []Result            `json:"checks"`
	Notices    []string            `json:"notices,omitempty"`
	RecordID   string              `json:"record_id,omitempty"`
}

func (r Report) ExitCode() int {
	switch r.Status {
	case "verified", "checked", "unchanged":
		return 0
	case "failed":
		return 1
	case "stale":
		return 3
	case "cancelled":
		return 130
	default:
		return 2
	}
}

type Request struct {
	Started         time.Time
	RequireVerified bool
	Session         *workspace.Session
	Tree            string
	Mode            string
	Plan            Plan
	Options         Options
	// Current checks the live input after verification. It must not rely on
	// mtime alone. Immutable patch input only needs the base ref revalidated.
	Current func(context.Context) (bool, error)
}

func Evaluate(ctx context.Context, q Request) (Report, error) {
	started := q.Started
	if started.IsZero() {
		started = time.Now()
	}
	s, o := q.Session, q.Options
	r := Report{Version: 1, Base: s.Base, BaseTree: s.BaseTree, Mode: q.Mode, Tree: q.Tree, PlanID: Fingerprint(q.Plan), Status: "error", Checks: []Result{}}
	if err := q.Plan.Validate(o); err != nil {
		return r, err
	}
	changes, err := s.Changes(ctx, s.BaseTree, q.Tree)
	if err != nil {
		return r, err
	}
	r.Changes = changes
	r.Violations = q.Plan.Policy.violations(changes)
	links, err := s.Inspect(ctx, q.Tree)
	if err != nil {
		return r, err
	}
	if len(links) > 0 {
		// Even a static-only verdict must not bless an escaping symlink.
		_, clean, err := s.Checkout(ctx, q.Tree)
		if err != nil {
			return r, err
		}
		clean()
	}
	hygiene, err := s.Hygiene(ctx, s.BaseTree, q.Tree)
	if err != nil {
		return r, err
	}
	r.Hygiene = hygiene
	var previous history.Record
	var state history.Store
	keys := map[string]string{}
	if o.State != "" {
		dir, err := history.Outside(s.Root, o.State)
		if err != nil {
			return r, fmt.Errorf("state: %w", err)
		}
		state, err = history.Open(dir)
		if err != nil {
			return r, err
		}
		previous, err = state.Latest()
		if err != nil && !os.IsNotExist(err) {
			r.Notices = append(r.Notices, "Unreadable checkpoint. Rechecking all selected inputs.")
			previous = history.Record{}
		}
		keys, err = cacheKeys(ctx, s, q.Tree, q.Plan.Checks, o)
		if err != nil {
			return r, err
		}
	}
	var mu sync.Mutex
	emit := func(e Event) {
		if o.Progress != nil {
			mu.Lock()
			defer mu.Unlock()
			o.Progress(e)
		}
	}
	checks := q.Plan.Checks
	r.Checks = make([]Result, len(checks))
	var selected []Check
	var index []int
	for i, c := range checks {
		result := Result{Name: c.Name, Kind: c.Kind, Status: "cancelled"}
		switch {
		case len(r.Violations) > 0:
			result.Status = "skipped"
			result.Reason = "patch rejected by policy"
		case !affected(c, changes):
			result.Status = "skipped"
			result.Reason = "no matching changed path"
		case c.Kind == "quick" && previous.Quick[c.Name].Valid(keys[c.Name], time.Now()):
			result.Status = "reused"
			result.Reason = "declared inputs unchanged"
		default:
			selected = append(selected, c)
			index = append(index, i)
		}
		r.Checks[i] = result
	}
	schedule(ctx, o.Jobs, o.BudgetMiB, selected, func(i int) {
		c := selected[i]
		emit(Event{c.Name, "start", c.Kind})
		res := q.run(ctx, c)
		r.Checks[index[i]] = res
		emit(Event{c.Name, "finish", res.Status})
	})
	r.Status = verdict(r)
	if q.RequireVerified && (r.Status == "unchanged" || r.Status == "checked") {
		r.Status = "failed"
		r.Notices = append(r.Notices, "A changed tree and at least one passing final check are required.")
	}
	if ctx.Err() != nil {
		r.Status = "cancelled"
	} else {
		current, err := s.BaseCurrent(ctx)
		if err != nil {
			return r, fmt.Errorf("recheck base: %w", err)
		}
		if current && q.Current != nil {
			current, err = q.Current(ctx)
			if err != nil {
				return r, fmt.Errorf("recheck input: %w", err)
			}
		}
		if !current {
			r.Status = "stale"
			r.Notices = append(r.Notices, "The input or base changed during verification. Run again on the new tree.")
		}
	}
	r.DurationMS = time.Since(started).Milliseconds()
	if o.State != "" && r.Status != "cancelled" {
		record := r.record(previous, keys)
		if err := state.Save(record); err != nil {
			return r, fmt.Errorf("save history: %w", err)
		}
		r.RecordID = record.ID
	}
	return r, nil
}

func affected(c Check, changes []workspace.Change) bool {
	if len(c.Paths) == 0 {
		return true
	}
	for _, change := range changes {
		if matches(c.Paths, change.Path) {
			return true
		}
	}
	return false
}

func verdict(r Report) string {
	final, failed := false, r.Hygiene != "" || len(r.Violations) > 0
	for _, c := range r.Checks {
		switch c.Status {
		case "error", "cancelled":
			return c.Status
		case "pass":
			if c.Kind == "final" {
				final = true
			}
		case "reused", "skipped":
		default:
			failed = true
		}
	}
	if failed {
		return "failed"
	}
	if len(r.Changes) == 0 {
		return "unchanged"
	}
	if final {
		return "verified"
	}
	return "checked"
}

func (q Request) execute(ctx context.Context, c Check, tree string) *runner.Result {
	dir, clean, err := q.Session.Checkout(ctx, tree)
	if err != nil {
		status := "error"
		if errors.Is(err, context.Canceled) {
			status = "cancelled"
		}
		return &runner.Result{Status: status, ExitCode: -1, Error: err.Error()}
	}
	defer clean()
	o := q.Options
	res := runner.Check(ctx, dir, c.Argv, o.PassEnv, c.timeout(o.Timeout), o.TailBytes)
	return &res
}

func (q Request) run(ctx context.Context, c Check) Result {
	candidate := q.execute(ctx, c, q.Tree)
	r := Result{Name: c.Name, Kind: c.Kind, Candidate: candidate, Status: candidate.Status, Reason: candidate.Error}
	if c.Kind == "witness" && candidate.Status == "pass" {
		base := q.execute(ctx, c, q.Session.BaseTree)
		r.Baseline = base
		switch {
		case base.Status == "error" || base.Status == "cancelled" || base.Status == "timeout":
			r.Status = base.Status
			r.Reason = "baseline: " + base.Error
		case base.Status == "pass":
			r.Status = "fail"
			r.Reason = "also passed on base; this witness does not distinguish the patch"
		case base.Status != "fail" || base.ExitCode != c.FailureExit || (!strings.Contains(base.Stdout.Tail, c.FailureContains) && !strings.Contains(base.Stderr.Tail, c.FailureContains)):
			r.Status = "fail"
			r.Reason = "base failed without the expected exit code and marker"
		default:
			r.Reason = "expected failure on base, passed on candidate"
		}
	} else if q.Options.Compare && candidate.Status == "fail" {
		base := q.execute(ctx, c, q.Session.BaseTree)
		r.Baseline = base
		switch base.Status {
		case "pass":
			r.Reason = "regression: passed on base"
		case "fail":
			r.Reason = "also failed on base; cause may differ"
		default:
			r.Reason = "baseline inconclusive: " + base.Error
		}
	}
	return r
}
