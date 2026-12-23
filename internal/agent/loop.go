// Package agent runs a bounded patch-proposal loop. A proposer has no say in
// the plan, the final verdict, or which bytes are ultimately exported.
package agent

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
)

type Request struct {
	PreviousEdits []replacement `json:"previous_rejected_edits,omitempty"`
	Version       int           `json:"version"`
	Task          string        `json:"task"`
	Base          string        `json:"base"`
	Attempt       int           `json:"attempt"`
	Limit         int           `json:"limit"`
	Policy        verify.Policy `json:"policy"`
	Feedback      string        `json:"feedback,omitempty"`
}

type Usage struct {
	InputTokens  int64 `json:"input_tokens"`
	CachedTokens int64 `json:"cached_tokens"`
	OutputTokens int64 `json:"output_tokens"`
}

type Proposal struct {
	Edits     []replacement
	DisplayUS *int64
	Tree      string
	Problem   string // a candidate rejection the proposer can fix
	Usage     *Usage
}

type Proposer interface {
	Propose(context.Context, *workspace.Session, Request) (Proposal, error)
}

type Attempt struct {
	DisplayUS *int64 `json:"first_chunk_write_us,omitempty"`
	Number    int    `json:"number"`
	Tree      string `json:"tree,omitempty"`
	Status    string `json:"status"`
	Detail    string `json:"detail,omitempty"`
	ProposeMS int64  `json:"propose_ms"`
	VerifyMS  int64  `json:"verify_ms"`
	Usage     *Usage `json:"usage,omitempty"`
}

type Result struct {
	Usage           *Usage         `json:"total_usage,omitempty"`
	Version         int            `json:"version"`
	Status          string         `json:"status"`
	Base            string         `json:"base"`
	DurationMS      int64          `json:"duration_ms"`
	FirstVerifiedMS *int64         `json:"first_verified_ms,omitempty"`
	Attempts        []Attempt      `json:"attempts"`
	Report          *verify.Report `json:"report,omitempty"`
	Problem         string         `json:"error,omitempty"`
}

func (r Result) ExitCode() int {
	switch r.Status {
	case "verified":
		return 0
	case "failed", "stalled", "timeout":
		return 1
	case "stale":
		return 3
	case "cancelled":
		return 130
	default:
		return 2
	}
}

type Loop struct {
	Session      *workspace.Session
	Proposer     Proposer
	Plan         verify.Plan
	Options      verify.Options
	Task, Output string
	Attempts     int
	Deadline     time.Duration
	IncludeLogs  bool
	OnAttempt    func(Attempt)
}

func (l Loop) Run(ctx context.Context) (result Result, err error) {
	start := time.Now()
	s := l.Session
	result = Result{Version: 1, Status: "failed", Base: s.Base, Attempts: []Attempt{}}
	if len(l.Task) > 32<<10 || strings.TrimSpace(l.Task) == "" {
		return result, errors.New("supply a non-empty --task up to 32 KiB")
	}
	if l.Attempts < 1 || l.Attempts > 10 || l.Deadline <= 0 || l.Deadline > 24*time.Hour {
		return result, errors.New("expected 1 to 10 attempts and a positive deadline up to 24h")
	}
	if err = l.Plan.Validate(l.Options); err != nil {
		return result, err
	}
	if !l.Plan.HasFinal() {
		return result, errors.New("run requires a trusted plan with a final check")
	}
	dest, err := s.Destination(l.Output)
	if err != nil {
		return result, err
	}
	ctx, cancel := context.WithTimeout(ctx, l.Deadline)
	defer cancel()
	defer func() {
		result.DurationMS = time.Since(start).Milliseconds()
		if len(result.Attempts) > 0 {
			result.Usage = &Usage{}
			for _, attempt := range result.Attempts {
				if attempt.Usage == nil {
					result.Usage = nil
					break
				}
				result.Usage.InputTokens += attempt.Usage.InputTokens
				result.Usage.CachedTokens += attempt.Usage.CachedTokens
				result.Usage.OutputTokens += attempt.Usage.OutputTokens
			}
		}
		if err != nil {
			result.Problem = err.Error()
			result.Status = "error"
			if errors.Is(ctx.Err(), context.DeadlineExceeded) {
				result.Status = "timeout"
				result.Problem = "run deadline exceeded"
			}
			if errors.Is(ctx.Err(), context.Canceled) {
				result.Status = "cancelled"
			}
			err = nil // preserve attempt evidence alongside the error in the result
		}
	}()
	request := Request{Version: 1, Task: l.Task, Base: s.Base, Limit: l.Attempts, Policy: l.Plan.Policy}
	seen := map[string]bool{}
	for i := 1; i <= l.Attempts; i++ {
		if err = ctx.Err(); err != nil {
			return result, err
		}
		current, e := s.BaseCurrent(ctx)
		if e != nil {
			return result, e
		}
		if !current {
			result.Status = "stale"
			result.Problem = "base moved before proposal"
			return result, nil
		}
		request.Attempt = i
		t := time.Now()
		p, e := l.Proposer.Propose(ctx, s, request)
		a := Attempt{DisplayUS: p.DisplayUS, Number: i, Tree: p.Tree, ProposeMS: time.Since(t).Milliseconds(), Usage: p.Usage}
		result.Report = nil
		switch {
		case e != nil:
			a.Status = "error"
		case p.Problem != "":
			a.Status = "rejected"
			a.Detail = clip(p.Problem, 2048)
		case p.Tree == s.BaseTree || p.Tree == "":
			a.Status = "rejected"
			a.Detail = "no change from base"
		case seen[p.Tree]:
			a.Status = "stalled"
			a.Detail = "same candidate already rejected"
		default:
			seen[p.Tree] = true
			var report verify.Report
			report, e = verify.Evaluate(ctx, verify.Request{Session: s, Mode: "run", Tree: p.Tree, Plan: l.Plan, Options: l.Options, RequireVerified: true})
			if e == nil {
				result.Report = &report
				a.Status = report.Status
				a.VerifyMS = report.DurationMS
				a.Detail = feedback(report, l.IncludeLogs)
			} else {
				a.Status = "error"
			}
		}
		result.Attempts = append(result.Attempts, a)
		if l.OnAttempt != nil {
			l.OnAttempt(a)
		}
		if e != nil {
			return result, e
		}
		if err = ctx.Err(); err != nil {
			return result, err
		}
		switch a.Status {
		case "verified":
			elapsed := time.Since(start).Milliseconds()
			result.FirstVerifiedMS = &elapsed
			result.Report.Patch, err = s.Export(ctx, p.Tree, dest)
			if err != nil {
				return result, err
			}
			result.Status = "verified"
			return result, nil
		case "stale", "cancelled", "error", "stalled":
			result.Status = a.Status
			return result, nil
		}
		request.Feedback = a.Detail
		request.PreviousEdits = p.Edits
	}
	return result, nil
}

func clip(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return "…" + strings.ToValidUTF8(s[len(s)-n:], "�")
}

func feedback(r verify.Report, logs bool) string {
	var b strings.Builder
	for _, v := range r.Violations {
		fmt.Fprintln(&b, "Scope:", stream.Line(v))
	}
	if r.Hygiene != "" {
		fmt.Fprintln(&b, "Diff hygiene failed.")
		if logs {
			fmt.Fprintln(&b, clip(r.Hygiene, 1024))
		}
	}
	for _, c := range r.Checks {
		if c.Status == "pass" || c.Status == "reused" || c.Status == "skipped" {
			continue
		}
		fmt.Fprintf(&b, "%s %s: %s\n", c.Name, c.Status, c.Reason)
		if logs && c.Candidate != nil {
			fmt.Fprintln(&b, clip(c.Candidate.Stdout.Tail, 1024), clip(c.Candidate.Stderr.Tail, 1024))
		}
		if b.Len() >= 4096 {
			break
		}
	}
	return clip(strings.TrimSpace(stream.Clean(b.String())), 4096)
}
