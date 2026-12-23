package cli

import (
	"context"
	"errors"
	"fmt"
	"time"

	"bolt.local/bh/internal/agent"
	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/workspace"
)

const runHelp = `Usage: bh run --task TEXT --plan FILE --out PATCH [options] -- proposer arg...
       bh run --task TEXT --plan FILE --out PATCH --model NAME --file PATH ...

The proposer starts from a clean copy of --base for each attempt. A command
reads one JSON request on stdin and writes a Git patch on stdout. Use
--agent-mode files if it edits the copy directly. Explicit commands and
checks have host access. Use trusted code and review the plan before running.

Model mode sends the task, scope, named files and retry feedback to the
chosen Chat Completions endpoint. Check output is excluded unless --share-logs
is set. A successful run exports a new patch and leaves the checkout alone.
`

func (a *app) run(ctx context.Context, args []string) (int, error) {
	f := a.flags("run", runHelp)
	var c common
	a.addCommon(f, &c)
	var model agent.Model
	var cmd agent.Command
	var loop agent.Loop
	f.StringVar(&loop.Task, "task", "", "requested change")
	f.StringVar(&loop.Output, "out", "", "new output patch outside the repository")
	f.IntVar(&loop.Attempts, "attempts", 3, "maximum proposal attempts (1–10)")
	f.DurationVar(&loop.Deadline, "deadline", 15*time.Minute, "maximum time for the proposal loop")
	f.BoolVar(&loop.IncludeLogs, "share-logs", false, "include bounded failed check output in proposer feedback")
	live := f.Bool("stream", false, "show model edit fragments on stderr as they arrive")
	mode := f.String("agent-mode", "patch", "command mode: patch or files")
	f.Func("agent-env", "additional environment variable for the proposer only", func(key string) error { cmd.PassEnv = append(cmd.PassEnv, key); return nil })
	f.StringVar(&model.Name, "model", "", "Chat Completions model identifier")
	f.StringVar(&model.Endpoint, "endpoint", "http://127.0.0.1:11434/v1/chat/completions", "complete model endpoint URL")
	f.StringVar(&model.KeyEnv, "api-key-env", "", "environment variable containing a model bearer token")
	f.Func("file", "UTF-8 file from the base to send to the model (repeatable)", func(name string) error { model.Files = append(model.Files, name); return nil })
	f.IntVar(&model.MaxTokens, "max-tokens", 2048, "completion token limit per model call")
	argv, err := trailing(f, args)
	if err != nil {
		return 2, err
	}
	loop.Plan, err = c.load(nil)
	if err != nil {
		return 2, err
	}
	loop.Options = c.opts
	if model.Name != "" {
		if len(argv) > 0 || len(cmd.PassEnv) > 0 || *mode != "patch" {
			return 2, errors.New("choose either --model or a proposer command")
		}
		if *live {
			if a.quiet {
				return 2, errors.New("choose --stream or --quiet")
			}
			model.Display = func(part string) { fmt.Fprint(a.err, stream.Clean(part)) }
		}
		model.Timeout = c.opts.Timeout
		if err = model.Validate(); err != nil {
			return 2, err
		}
		loop.Proposer = model
	} else {
		if *live || len(argv) == 0 || len(model.Files) > 0 || model.KeyEnv != "" {
			return 2, errors.New("expected a proposer after -- or a model with --file")
		}
		if *mode != "files" && *mode != "patch" {
			return 2, errors.New("agent-mode must be patch or files")
		}
		opts := c.opts
		opts.PassEnv = cmd.PassEnv
		if err = opts.Validate(); err != nil {
			return 2, err
		}
		cmd.Argv = argv
		cmd.Files = *mode == "files"
		cmd.Timeout = c.opts.Timeout
		loop.Proposer = cmd
	}
	s, err := workspace.Open(ctx, c.repo, c.base)
	if err != nil {
		return 2, err
	}
	defer s.Close()
	loop.Session = s
	if !a.json && !a.quiet {
		loop.OnAttempt = func(t agent.Attempt) {
			fmt.Fprintf(a.out, "  Attempt %d/%d  ·  %s  ·  %dms\n", t.Number, loop.Attempts, t.Status, t.ProposeMS+t.VerifyMS)
			if t.Usage != nil {
				fmt.Fprintf(a.out, "    %d input (%d cached)  ·  %d output tokens\n", t.Usage.InputTokens, t.Usage.CachedTokens, t.Usage.OutputTokens)
			}
			if t.Detail != "" {
				fmt.Fprintln(a.out, "    "+stream.Line(t.Detail))
			}
		}
	}
	result, err := loop.Run(ctx)
	if err != nil {
		return 2, err
	}
	if a.json {
		return result.ExitCode(), a.encode(result)
	}
	if result.Report != nil {
		if err = a.render(*result.Report); err != nil {
			return 2, err
		}
	}
	if result.Problem != "" {
		fmt.Fprintln(a.err, "bh:", stream.Clean(result.Problem))
	}
	if result.Status != "verified" {
		fmt.Fprintf(a.out, "  %s  ·  no patch exported\n", result.Status)
	}
	if !a.quiet {
		fmt.Fprintf(a.out, "  %d attempts  ·  %dms total\n", len(result.Attempts), result.DurationMS)
	}
	return result.ExitCode(), nil
}
