package cli

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"time"

	"bolt.local/bh/internal/history"
	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
	"golang.org/x/term"
)

const watchHelp = `Usage: bh watch [options] [-- command arg...]

Watch the working tree. Run only on trusted projects. The explicit plan and
command are fixed at startup. New edits cancel superseded checks. The watcher
uses Git listings and file metadata, then checks full contents about once a
minute while idle. Use r to force a new check, p to pause, q to exit.

In --json mode, stdout contains one JSON report per completed run.
`

type watchResult struct {
	report verify.Report
	err    error
}
type changeEvent struct {
	refresh bool
	err     error
}

func (a *app) watch(ctx context.Context, args []string) (int, error) {
	f := a.flags("watch", watchHelp)
	var c common
	a.addCommon(f, &c)
	interval := f.Duration("interval", time.Second, "minimum pause between metadata scans")
	limit := f.Int("max-runs", 0, "stop after N completed reports (0 = unlimited)")
	tracked := f.Bool("tracked-only", false, "omit untracked files")
	argv, err := trailing(f, args)
	if err != nil {
		return 2, err
	}
	if *interval < 100*time.Millisecond || *interval > time.Minute || *limit < 0 {
		return 2, errors.New("interval must be 100ms–1m and max-runs nonnegative")
	}
	plan, err := c.load(argv)
	if err != nil {
		return 2, err
	}
	c.opts.Progress = nil // only the controller writes the terminal
	sensor, err := workspace.Open(ctx, c.repo, c.base)
	if err != nil {
		return 2, err
	}
	defer sensor.Close()
	if c.opts.State != "" {
		if _, err := history.Outside(sensor.Root, c.opts.State); err != nil {
			return 2, err
		}
	}
	keys, restore, err := a.keyboard()
	if err != nil {
		return 2, err
	}
	defer restore()
	if !a.json && !a.quiet {
		fmt.Fprintln(a.out, a.paint("1;36", "BOLT  /  WATCH"), " ", stream.Line(sensor.Root))
		if keys != nil {
			fmt.Fprintln(a.out, "r  rerun    p  pause or resume    q  quit")
		} else {
			fmt.Fprintln(a.out, "Press Ctrl+C to stop.")
		}
	}
	monitorCtx, stop := context.WithCancel(ctx)
	events := make(chan changeEvent, 1)
	go monitor(monitorCtx, sensor, *tracked, *interval, events)
	defer func() {
		stop()
		for range events {
		}
	}()
	input := workspace.Input{Mode: "worktree", TrackedOnly: *tracked}
	run := func(ctx context.Context, previous string) (verify.Report, error) {
		started := time.Now()
		s, err := workspace.Open(ctx, sensor.Root, c.base)
		if err != nil {
			return verify.Report{}, err
		}
		defer s.Close()
		tree, err := s.Snapshot(ctx, input)
		if err != nil {
			return verify.Report{}, err
		}
		if previous != "" && previous == s.Base+"/"+tree {
			return verify.Report{Status: "same"}, nil
		}
		return verify.Evaluate(ctx, verify.Request{Session: s, Tree: tree, Mode: "watch", Plan: plan, Started: started, Options: c.opts, Current: func(ctx context.Context) (bool, error) {
			fresh, e := s.Snapshot(ctx, input)
			return tree == fresh, e
		}})
	}
	return a.watchLoop(ctx, events, keys, *limit, run)
}

func monitor(ctx context.Context, s *workspace.Session, tracked bool, interval time.Duration, out chan<- changeEvent) {
	defer close(out)
	last := ""
	lastRefresh := time.Now()
	for {
		start := time.Now()
		key, err := s.Stamp(ctx, tracked)
		refresh := time.Since(lastRefresh) >= time.Minute
		if err != nil || last != key || refresh {
			select {
			case out <- changeEvent{refresh: refresh && last == key, err: err}:
			case <-ctx.Done():
				return
			}
			last = key
			lastRefresh = time.Now()
		}
		// Bound idle scanning duty on very large repositories.
		delay := min(time.Minute, max(interval, time.Since(start)*5))
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-timer.C:
		}
	}
}

// watchLoop owns the sole running check and coalesces pending changes. A
// cancelled run cannot publish a terminal verdict after its replacement.
func (a *app) watchLoop(ctx context.Context, events <-chan changeEvent, keys <-chan byte, limit int, run func(context.Context, string) (verify.Report, error)) (int, error) {
	results := make(chan watchResult, 1)
	var cancel context.CancelFunc
	paused, pending, obsolete := false, false, false
	completed := 0
	previous := ""
	defer func() {
		if cancel != nil {
			cancel()
			<-results
		}
	}()
	say := func(msg string) {
		if !a.quiet && !a.json {
			fmt.Fprintln(a.out, msg)
		}
	}
	invalidate := func() {
		pending = true
		if cancel != nil && !obsolete {
			obsolete = true
			cancel()
		}
	}
	for {
		if pending && !paused && cancel == nil {
			pending, obsolete = false, false
			child, stop := context.WithCancel(ctx)
			cancel = stop
			say("Checking…")
			go func(last string) { r, err := run(child, last); results <- watchResult{r, err} }(previous)
		}
		select {
		case <-ctx.Done():
			return 130, nil
		case key, ok := <-keys:
			if !ok {
				keys = nil
				continue
			}
			switch key {
			case 3:
				return 130, nil
			case 'q', 'Q', 4:
				say("Stopped.")
				return 0, nil
			case 'p', 'P':
				previous = ""
				paused = !paused
				invalidate()
				if paused {
					say("Paused. Press p to resume.")
				} else {
					say("Resumed.")
				}
			case 'r', 'R':
				previous = ""
				paused = false
				invalidate()
				say("Rerun requested.")
			}
		case e, ok := <-events:
			if !ok {
				return 130, nil
			}
			if e.err != nil {
				if ctx.Err() != nil {
					return 130, nil
				}
				return 2, e.err
			}
			if !e.refresh || cancel == nil {
				invalidate()
			}
		case result := <-results:
			cancel()
			cancel = nil
			if obsolete {
				continue
			}
			if ctx.Err() != nil {
				return 130, nil
			}
			if result.err != nil {
				return 2, result.err
			}
			r := result.report
			if r.Status == "same" {
				say("No content change.")
				continue
			}
			previous = r.Base + "/" + r.Tree
			if err := a.render(r); err != nil {
				return 2, err
			}
			completed++
			if completed == limit {
				return r.ExitCode(), nil
			}
			if r.Status == "stale" {
				previous = ""
				pending = true
			}
		}
	}
}

// Raw input disables terminal newline processing on Unix.
type lineWriter struct{ io.Writer }

func (w lineWriter) Write(p []byte) (int, error) {
	_, err := w.Writer.Write(bytes.ReplaceAll(p, []byte("\n"), []byte("\r\n")))
	if err != nil {
		return 0, err
	}
	return len(p), nil
}

func (a *app) keyboard() (<-chan byte, func(), error) {
	in, ok := a.in.(*os.File)
	if !ok || a.json || a.quiet || !terminal(a.out) || !term.IsTerminal(int(in.Fd())) {
		return nil, func() {}, nil
	}
	fd := int(in.Fd())
	old, err := term.MakeRaw(fd)
	if err != nil {
		return nil, nil, err
	}
	original := a.out
	a.out = lineWriter{original}
	done := make(chan struct{})
	keys := make(chan byte, 8)
	go func() {
		defer close(keys)
		var buf [1]byte
		for {
			if _, err := io.ReadFull(in, buf[:]); err != nil {
				return
			}
			select {
			case keys <- buf[0]:
			case <-done:
				return
			}
		}
	}()
	return keys, func() { close(done); a.out = original; _ = term.Restore(fd, old) }, nil
}
