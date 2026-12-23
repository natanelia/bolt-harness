package cli

import (
	"fmt"
	"strings"

	"bolt.local/bh/internal/runner"
	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/verify"
)

func (a *app) paint(code, text string) string {
	if !a.color {
		return text
	}
	return "\x1b[" + code + "m" + text + "\x1b[0m"
}
func (a *app) render(r verify.Report) error {
	if a.json {
		return a.encode(r)
	}
	w := a.out
	var added, deleted int
	for _, c := range r.Changes {
		added += c.Added
		deleted += c.Deleted
	}
	if !a.quiet {
		fmt.Fprintf(w, "\n  %s  %s   %.10s → %.10s\n", a.paint("1;36", "BOLT"), r.Mode, r.BaseTree, r.Tree)
		fmt.Fprintf(w, "  %d files    %s  %s\n\n", len(r.Changes), a.paint("32", fmt.Sprintf("+%d", added)), a.paint("31", fmt.Sprintf("−%d", deleted)))
		for i, c := range r.Changes {
			if !a.verbose && i == 10 {
				fmt.Fprintf(w, "    … %d more (use --verbose)\n", len(r.Changes)-i)
				break
			}
			stat := fmt.Sprintf("+%d −%d", c.Added, c.Deleted)
			if c.Binary {
				stat = "binary"
			}
			fmt.Fprintf(w, "    %s  %s  %s\n", c.Kind, stream.Line(c.Path), a.paint("2", stat))
		}
		if len(r.Changes) > 0 {
			fmt.Fprintln(w)
		}
		if r.Hygiene == "" {
			fmt.Fprintf(w, "  %s  diff hygiene\n", a.paint("32", "PASS"))
		}
	}
	if r.Hygiene != "" {
		fmt.Fprintf(w, "  %s  diff hygiene\n", a.paint("31", "FAIL"))
		a.log(r.Hygiene)
	}
	for _, v := range r.Violations {
		fmt.Fprintf(w, "  %s  %s\n", a.paint("31", "DENY"), stream.Line(v))
	}
	final := false
	for _, c := range r.Checks {
		if c.Kind == "final" {
			final = true
		}
		ok := c.Status == "pass" || c.Status == "reused" || c.Status == "skipped"
		if a.quiet && ok {
			continue
		}
		color := "31"
		if ok {
			color = "32"
			if c.Status != "pass" {
				color = "36"
			}
		}
		label := a.paint(color, strings.ToUpper(c.Status))
		fmt.Fprintf(w, "  %s  %s", label, c.Name)
		if c.Candidate != nil {
			fmt.Fprintf(w, "  %dms", c.Candidate.DurationMS)
		}
		if c.Reason != "" {
			fmt.Fprintf(w, "  · %s", stream.Line(c.Reason))
		}
		fmt.Fprintln(w)
		if !ok || a.verbose {
			a.output("candidate", c.Candidate)
			a.output("base", c.Baseline)
		}
	}
	for _, n := range r.Notices {
		fmt.Fprintf(w, "  !  %s\n", stream.Line(n))
	}
	if !a.quiet && !final {
		fmt.Fprintln(w, "  No final test ran. Add -- followed by a trusted command to verify behavior.")
	}
	if r.Patch != nil {
		fmt.Fprintf(w, "  Patch  %s  (%d bytes)\n", stream.Line(r.Patch.Path), r.Patch.Bytes)
	}
	color := "1;31"
	if r.ExitCode() == 0 {
		color = "1;36"
		if r.Status == "verified" {
			color = "1;32"
		}
	}
	_, err := fmt.Fprintf(w, "\n  %s  ·  %dms\n", a.paint(color, strings.ToUpper(r.Status)), r.DurationMS)
	return err
}

func (a *app) log(s string) {
	for _, line := range strings.Split(strings.TrimRight(stream.Clean(s), "\n"), "\n") {
		fmt.Fprintln(a.out, "        │", line)
	}
}
func (a *app) output(label string, r *runner.Result) {
	if r == nil {
		return
	}
	for _, o := range []struct {
		name, text string
		total      int64
		cut        bool
	}{
		{"stdout", r.Stdout.Tail, r.Stdout.Bytes, r.Stdout.Truncated}, {"stderr", r.Stderr.Tail, r.Stderr.Bytes, r.Stderr.Truncated},
	} {
		if o.total == 0 {
			continue
		}
		extra := ""
		if o.cut {
			extra = ", tail only"
		}
		fmt.Fprintf(a.out, "      %s %s (%d bytes%s)\n", label, o.name, o.total, extra)
		a.log(o.text)
	}
}
