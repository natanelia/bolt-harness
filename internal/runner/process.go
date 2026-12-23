// Package runner supervises project commands and Git plumbing.
package runner

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"time"

	"bolt.local/bh/internal/stream"
)

// Start with exec.Command, not CommandContext. Set up the entire process group
// before cancellation can race with a child starting its own subprocesses.
func Run(ctx context.Context, cmd *exec.Cmd) error {
	if err := ctx.Err(); err != nil {
		return err
	}

	stop, err := start(cmd)
	if err != nil {
		return err
	}
	defer stop()
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	select {
	case err := <-done:
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return err
	case <-ctx.Done():
		stop()
		<-done
		return ctx.Err()
	}
}

// Environment passes through common developer settings, excluding arbitrary
// tokens, Git overrides, preload hooks and credentials. This is not a sandbox.
func Environment(dir string, pass []string) []string {
	allowed := make(map[string]bool)
	for _, key := range strings.Fields("PATH HOME USER LOGNAME TMP TEMP TMPDIR LANG LC_ALL LC_CTYPE TZ SHELL SYSTEMROOT WINDIR SYSTEMDRIVE USERPROFILE APPDATA LOCALAPPDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA COMMONPROGRAMFILES COMSPEC PATHEXT HOMEDRIVE HOMEPATH NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE GOROOT GOPATH GOCACHE GOMODCACHE RUSTUP_HOME CARGO_HOME JAVA_HOME DOTNET_ROOT VIRTUAL_ENV XDG_CACHE_HOME SDKROOT DEVELOPER_DIR") {
		allowed[key] = true
	}
	for _, key := range pass {
		allowed[strings.ToUpper(key)] = true
	}
	var env []string
	for _, entry := range os.Environ() {
		key, _, _ := strings.Cut(entry, "=")
		if allowed[strings.ToUpper(key)] {
			env = append(env, entry)
		}
	}
	return append(env, "PWD="+dir, "NO_COLOR=1", "TERM=dumb", "GIT_TERMINAL_PROMPT=0", "GIT_CEILING_DIRECTORIES="+dir)
}

type Result struct {
	Status     string         `json:"status"`
	ExitCode   int            `json:"exit_code"`
	DurationMS int64          `json:"duration_ms"`
	Error      string         `json:"error,omitempty"`
	Stdout     stream.Summary `json:"stdout"`
	Stderr     stream.Summary `json:"stderr"`
}

// Check launches direct argv only. A missing executable, a signal and a normal
// nonzero exit are different evidence, in particular for regression witnesses.
func Check(ctx context.Context, dir string, argv, pass []string, timeout time.Duration, tail int) Result {
	started := time.Now()
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	out, stderr := stream.New(tail), stream.New(tail)
	cmd := exec.Command(argv[0], argv[1:]...)
	cmd.WaitDelay = 500 * time.Millisecond // Limit pipe draining if a test child outlives its parent.
	cmd.Dir = dir
	cmd.Env = Environment(dir, pass)
	cmd.Stdout, cmd.Stderr = out, stderr
	err := Run(ctx, cmd)
	r := Result{DurationMS: time.Since(started).Milliseconds(), ExitCode: -1, Stdout: out.Summary(), Stderr: stderr.Summary()}
	if cmd.ProcessState != nil {
		r.ExitCode = cmd.ProcessState.ExitCode()
	}
	var exit *exec.ExitError
	switch {
	case err == nil:
		r.Status = "pass"
	case errors.Is(err, context.DeadlineExceeded):
		r.Status = "timeout"
		r.Error = fmt.Sprintf("timed out after %s", timeout)
	case errors.Is(err, context.Canceled):
		r.Status = "cancelled"
		r.Error = err.Error()
	case errors.As(err, &exit) && r.ExitCode > 0:
		r.Status = "fail"
		r.Error = err.Error()
	default:
		r.Status = "error"
		r.Error = err.Error()
	}
	return r
}
