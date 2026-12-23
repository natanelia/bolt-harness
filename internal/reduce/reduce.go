// Package reduce uses bounded delta debugging to remove unnecessary whole-file
// changes. Its conclusions are relative to the user's witness and final checks.
package reduce

import (
	"context"
	"errors"
	"time"

	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
)

type Trial struct {
	Tree       string `json:"tree"`
	Files      int    `json:"files"`
	Status     string `json:"status"`
	DurationMS int64  `json:"duration_ms"`
}
type Result struct {
	Version       int           `json:"version"`
	Status        string        `json:"status"`
	OriginalTree  string        `json:"original_tree"`
	OriginalFiles int           `json:"original_files"`
	Removed       []string      `json:"removed"`
	Trials        []Trial       `json:"trials"`
	Exhausted     bool          `json:"budget_exhausted"`
	DurationMS    int64         `json:"duration_ms"`
	Report        verify.Report `json:"report"`
}

type Reducer struct {
	Session *workspace.Session
	Plan    verify.Plan
	Options verify.Options
	Trials  int
	Output  string
}

func (d Reducer) Run(ctx context.Context, tree string) (result Result, err error) {
	start := time.Now()
	defer func() { result.DurationMS = time.Since(start).Milliseconds() }()
	if d.Trials < 1 || d.Trials > 128 {
		return result, errors.New("trials must be between 1 and 128")
	}
	hasWitness := false
	for _, c := range d.Plan.Checks {
		if c.Kind == "witness" {
			hasWitness = true
		}
	}
	if !d.Plan.HasFinal() || !hasWitness {
		return result, errors.New("reduce requires both a witness and an independent final check")
	}
	dest, err := d.Session.Destination(d.Output)
	if err != nil {
		return result, err
	}
	evaluate := func(candidate string) (verify.Report, error) {
		return verify.Evaluate(ctx, verify.Request{Session: d.Session, Plan: d.Plan, Options: d.Options, Tree: candidate, Mode: "reduce", RequireVerified: true})
	}
	original, err := evaluate(tree)
	if err != nil {
		return result, err
	}
	result = Result{Version: 1, Status: original.Status, OriginalTree: tree, OriginalFiles: len(original.Changes), Report: original, Trials: []Trial{}, Removed: []string{}}
	if original.Status != "verified" {
		return result, nil
	}
	// None of the trial results can authorize export. Always run a fresh
	// confirmation on the winning tree after the search.
	best := original
	groups := 2
search:
	for len(best.Changes) > 1 {
		files := best.Changes
		groups = min(groups, len(files))
		for i := 0; i < groups; i++ {
			if len(result.Trials) >= d.Trials {
				result.Exhausted = true
				break search
			}
			lo, hi := i*len(files)/groups, (i+1)*len(files)/groups
			subset := append(files[:lo:lo], files[hi:]...)
			candidate, e := d.Session.Subset(ctx, d.Session.BaseTree, subset)
			if e != nil {
				return result, e
			}
			report, e := evaluate(candidate)
			if e != nil {
				return result, e
			}
			result.Trials = append(result.Trials, Trial{candidate, len(subset), report.Status, report.DurationMS})
			switch report.Status {
			case "verified":
				for _, c := range files[lo:hi] {
					result.Removed = append(result.Removed, c.Path)
				}
				best = report
				groups = max(2, groups-1)
				continue search
			case "failed":
				continue
			default:
				result.Report, result.Status = report, report.Status
				return result, nil
			}
		}
		if groups == len(files) {
			break
		}
		groups = min(len(files), groups*2)
	}
	result.Report, err = evaluate(best.Tree)
	if err != nil {
		return result, err
	}
	result.Status = result.Report.Status
	if result.Status == "verified" {
		result.Report.Patch, err = d.Session.Export(ctx, best.Tree, dest)
	}
	return result, err
}
