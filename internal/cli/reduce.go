package cli

import (
	"context"
	"errors"
	"fmt"
	"os"
	"time"

	"bolt.local/bh/internal/reduce"
	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/workspace"
)

const reduceHelp = `Usage: bh reduce --patch FILE --plan FILE --out NEW.patch [options]

Try removing whole-file changes from an already passing Git patch. A witness
and an independent final check are required. All commands may run repeatedly
with host access. Review the resulting diff for intent before using it.
`

func (a *app) reduce(ctx context.Context, args []string) (int, error) {
	f := a.flags("reduce", reduceHelp)
	var c common
	a.addCommon(f, &c)
	patch := f.String("patch", "", "input patch file or - for stdin")
	output := f.String("out", "", "new output patch outside the repository")
	trials := f.Int("trials", 12, "maximum subset trials, excluding initial and final checks")
	deadline := f.Duration("deadline", 15*time.Minute, "overall time limit for reduction")
	if err := f.Parse(args); err != nil {
		return 2, err
	}
	if f.NArg() != 0 || *patch == "" || *deadline <= 0 || *deadline > 24*time.Hour {
		return 2, errors.New("expected --patch FILE and a deadline up to 24h")
	}
	plan, err := c.load(nil)
	if err != nil {
		return 2, err
	}
	ctx, cancel := context.WithTimeout(ctx, *deadline)
	defer cancel()
	s, err := workspace.Open(ctx, c.repo, c.base)
	if err != nil {
		return 2, err
	}
	defer s.Close()
	input := a.in
	if *patch != "-" {
		file, err := os.Open(*patch)
		if err != nil {
			return 2, err
		}
		defer file.Close()
		input = file
	}
	tree, err := s.Apply(ctx, s.BaseTree, input)
	if err != nil {
		return 2, err
	}
	d := reduce.Reducer{Session: s, Plan: plan, Options: c.opts, Trials: *trials, Output: *output}
	result, err := d.Run(ctx, tree)
	if err != nil {
		return 2, err
	}
	code := result.Report.ExitCode()
	if a.json {
		return code, a.encode(result)
	}
	if !a.quiet {
		fmt.Fprintf(a.out, "  %d → %d files  ·  %d trials  ·  %dms\n", result.OriginalFiles, len(result.Report.Changes), len(result.Trials), result.DurationMS)
		for _, name := range result.Removed {
			fmt.Fprintln(a.out, "    Removed", stream.Line(name))
		}
		if result.Exhausted {
			fmt.Fprintln(a.out, "  Trial budget reached. Further reductions may exist.")
		}
	}
	return code, a.render(result.Report)
}
