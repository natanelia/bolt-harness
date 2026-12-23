// Package cli implements bh's terminal and JSON interfaces.
package cli

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"runtime"
	"strings"
	"time"

	"bolt.local/bh/internal/history"
	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
)

const Version = "0.1.0"
const usage = `Bolt Harness  ·  bh ` + Version + `

Verify coding-agent patches in disposable Git snapshots.

  bh demo                                    Try two fixes offline
  bh check [options] [-- command arg...]    Check a candidate
  bh watch [options] [-- command arg...]    Recheck as files change
  bh run --task TEXT --plan FILE --out PATCH Generate and verify a patch
  bh edit --recipe FILE --out PATCH          Expand a reviewed operation
  bh reduce --patch FILE --plan FILE --out PATCH
                                             Remove unrelated file changes
  bh history --state DIR [--limit N]        Inspect compact run receipts
  bh version                                 Print the build target

Examples
  bh check                                  Inspect working changes
  bh check --patch fix.diff -- go test ./...
  bh check --staged --plan review.json --compare
  bh check --base main --rev HEAD --json -- npm test

Run bh check --help for input modes, safety and exit codes.
`

type app struct {
	in                          io.Reader
	out, err                    io.Writer
	json, verbose, quiet, color bool
}

func terminal(w io.Writer) bool {
	f, ok := w.(*os.File)
	if !ok {
		return false
	}
	st, err := f.Stat()
	return err == nil && st.Mode()&os.ModeCharDevice != 0
}

func Main(ctx context.Context, args []string, in io.Reader, out, errOut io.Writer) int {
	a := &app{in: in, out: out, err: errOut, color: terminal(out) && os.Getenv("NO_COLOR") == "" && os.Getenv("TERM") != "dumb" && colorSupported()}
	if len(args) == 0 {
		fmt.Fprint(out, usage)
		return 0
	}
	var code int
	var err error
	switch args[0] {
	case "help", "-h", "--help":
		fmt.Fprint(out, usage)
		return 0
	case "version", "--version", "-v":
		fmt.Fprintf(out, "bh %s  %s/%s\n", Version, runtime.GOOS, runtime.GOARCH)
		return 0
	case "demo":
		code, err = a.demo(ctx, args[1:])
	case "_demo":
		code, err = a.demoProbe(args[1:])
	case "watch":
		code, err = a.watch(ctx, args[1:])
	case "check":
		code, err = a.check(ctx, args[1:])
	case "run":
		code, err = a.run(ctx, args[1:])
	case "edit":
		code, err = a.edit(ctx, args[1:])
	case "reduce":
		code, err = a.reduce(ctx, args[1:])
	case "history":
		code, err = a.history(args[1:])
	default:
		err = fmt.Errorf("unknown command %q. Run bh --help", args[0])
	}
	if err == nil {
		return code
	}
	if errors.Is(err, flag.ErrHelp) {
		return 0
	}
	code = 2
	status := "error"
	if ctx.Err() != nil {
		code = 130
		status = "cancelled"
		err = ctx.Err()
	}
	if a.json {
		_ = a.encode(map[string]any{"version": 1, "status": status, "error": err.Error()})
	} else {
		fmt.Fprintln(errOut, "bh:", stream.Clean(err.Error()))
	}
	return code
}

func (a *app) encode(v any) error {
	e := json.NewEncoder(a.out)
	e.SetEscapeHTML(false)
	return e.Encode(v)
}

func (a *app) flags(name, help string) *flag.FlagSet {
	f := flag.NewFlagSet(name, flag.ContinueOnError)
	f.SetOutput(io.Discard)
	f.Usage = func() {
		fmt.Fprintln(a.out, help)
		f.SetOutput(a.out)
		f.PrintDefaults()
		f.SetOutput(io.Discard)
	}
	f.BoolVar(&a.json, "json", false, "emit one versioned JSON result to stdout")
	return f
}

type common struct {
	repo, base, plan string
	opts             verify.Options
}

func (a *app) addCommon(f *flag.FlagSet, c *common) {
	f.StringVar(&c.repo, "repo", ".", "path to a Git working tree")
	f.StringVar(&c.base, "base", "HEAD", "baseline commit, branch or tag")
	f.StringVar(&c.plan, "plan", "", "explicitly trusted JSON check plan")
	f.IntVar(&c.opts.Jobs, "jobs", min(runtime.GOMAXPROCS(0), 4), "maximum concurrent checks (1–32)")
	f.IntVar(&c.opts.BudgetMiB, "budget-mib", 1024, "sum of admitted check estimates, in MiB")
	f.DurationVar(&c.opts.Timeout, "timeout", 5*time.Minute, "maximum duration per command")
	f.IntVar(&c.opts.TailBytes, "tail-bytes", 8192, "retained bytes per stdout/stderr stream (1024–65536)")
	f.BoolVar(&c.opts.Compare, "compare", false, "rerun failing commands on the base")
	f.StringVar(&c.opts.State, "state", "", "opt in to receipts and quick reuse outside the repository")
	f.Func("pass-env", "also pass this environment variable to checks (repeatable)", func(key string) error { c.opts.PassEnv = append(c.opts.PassEnv, key); return nil })
	f.BoolVar(&a.verbose, "verbose", false, "include successful output and timing details")
	f.BoolVar(&a.quiet, "quiet", false, "print only the verdict and failures")
	c.opts.Progress = func(e verify.Event) {
		if a.json || a.quiet || !terminal(a.err) {
			return
		}
		if e.Stage == "start" {
			fmt.Fprintf(a.err, "  …  %s  (%s)\n", e.Name, e.Detail)
		}
	}
}

func (c common) load(argv []string) (verify.Plan, error) {
	plan := verify.Plan{Version: 1, Checks: []verify.Check{}}
	if c.plan != "" {
		f, err := os.Open(c.plan)
		if err != nil {
			return plan, err
		}
		defer f.Close()
		plan = verify.Plan{}
		if err = verify.Decode(f, &plan); err != nil {
			return plan, fmt.Errorf("read plan: %w", err)
		}
		if len(plan.Checks) == 0 {
			return plan, errors.New("plan has no checks")
		}
	}
	if len(argv) > 0 {
		plan.Checks = append(plan.Checks, verify.Check{Name: "command", Kind: "final", Argv: argv})
	}
	return plan, plan.Validate(c.opts)
}

func trailing(f *flag.FlagSet, args []string) ([]string, error) {
	for i, v := range args {
		if v == "--" {
			if len(args) == i+1 {
				return nil, errors.New("expected a command after --")
			}
			if err := f.Parse(args[:i]); err != nil {
				return nil, err
			}
			if f.NArg() != 0 {
				return nil, fmt.Errorf("unexpected argument %q", f.Arg(0))
			}
			return args[i+1:], nil
		}
	}
	if err := f.Parse(args); err != nil {
		return nil, err
	}
	if f.NArg() != 0 {
		return nil, fmt.Errorf("unexpected argument %q. Put an executable and its arguments after --", f.Arg(0))
	}
	return nil, nil
}

const checkHelp = `Usage: bh check [options] [-- command arg...]

Default input includes staged, unstaged and non-ignored new files. Use only
one of --staged, --rev and --patch. A patch is applied against --base alone.

Without a plan or command, Bolt only inspects the diff. Explicit commands
run as your user on the host, with disposable files. Use trusted code only.

Exit 0 clean / 1 rejected / 2 error / 3 stale / 130 cancelled.
`

func (a *app) check(ctx context.Context, args []string) (int, error) {
	f := a.flags("check", checkHelp)
	var c common
	a.addCommon(f, &c)
	patch := f.String("patch", "", "Git patch file, or - for stdin")
	staged := f.Bool("staged", false, "inspect only the Git index")
	rev := f.String("rev", "", "inspect a committed revision")
	tracked := f.Bool("tracked-only", false, "omit untracked files in working mode")
	require := f.Bool("require-verified", false, "reject unchanged or static-only results")
	argv, err := trailing(f, args)
	if err != nil {
		return 2, err
	}
	input := workspace.Input{Mode: "worktree", TrackedOnly: *tracked}
	for _, mode := range []struct {
		on   bool
		name string
	}{{*patch != "", "patch"}, {*staged, "staged"}, {*rev != "", "revision"}} {
		if !mode.on {
			continue
		}
		if input.Mode != "worktree" || *tracked {
			return 2, errors.New("--staged, --rev, --patch and --tracked-only are mutually exclusive")
		}
		input.Mode = mode.name
	}
	input.Rev = *rev
	plan, err := c.load(argv)
	if err != nil {
		return 2, err
	}
	start := time.Now()
	s, err := workspace.Open(ctx, c.repo, c.base)
	if err != nil {
		return 2, err
	}
	defer s.Close()
	q := verify.Request{Started: start, RequireVerified: *require, Session: s, Mode: input.Mode, Plan: plan, Options: c.opts}
	if *patch != "" {
		r := a.in
		if *patch != "-" {
			file, err := os.Open(*patch)
			if err != nil {
				return 2, err
			}
			defer file.Close()
			r = file
		}
		q.Tree, err = s.Apply(ctx, s.BaseTree, r)
	} else {
		q.Tree, err = s.Snapshot(ctx, input)
		q.Current = func(ctx context.Context) (bool, error) {
			now, err := s.Snapshot(ctx, input)
			return now == q.Tree, err
		}
	}
	if err != nil {
		return 2, err
	}
	report, err := verify.Evaluate(ctx, q)
	if err != nil {
		return 2, err
	}
	return report.ExitCode(), a.render(report)
}

func (a *app) history(args []string) (int, error) {
	f := a.flags("history", "Usage: bh history --state DIR [--limit N] [--json]\n")
	dir := f.String("state", "", "receipt directory")
	limit := f.Int("limit", 10, "number of runs (1–1000)")
	if err := f.Parse(args); err != nil {
		return 2, err
	}
	if f.NArg() != 0 || *dir == "" || *limit < 1 || *limit > 1000 {
		return 2, errors.New("expected --state DIR and a limit from 1 to 1000")
	}
	if _, err := os.Stat(*dir); err != nil {
		return 2, err
	}
	store, err := history.Open(*dir)
	if err != nil {
		return 2, err
	}
	records, err := store.Recent(*limit)
	if err != nil {
		return 2, err
	}
	if a.json {
		return 0, a.encode(map[string]any{"version": 1, "runs": records})
	}
	if len(records) == 0 {
		fmt.Fprintln(a.out, "No runs recorded.")
		return 0, nil
	}
	fmt.Fprintln(a.out, "WHEN (UTC)            RESULT      TREE          FILES     TIME   REUSED")
	for _, r := range records {
		fmt.Fprintf(a.out, "%-20s  %-10s  %-12.12s  %5d  %6dms  %5d\n", r.Time.UTC().Format("2006-01-02 15:04:05"), stream.Line(strings.ToUpper(r.Status)), stream.Line(r.Tree), r.Files, r.DurationMS, r.Reused)
	}
	return 0, nil
}
