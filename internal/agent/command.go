package agent

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"time"

	"bolt.local/bh/internal/runner"
	"bolt.local/bh/internal/stream"
	"bolt.local/bh/internal/workspace"
)

type Command struct {
	Argv    []string
	PassEnv []string
	Timeout time.Duration
	Files   bool
}

// spool keeps proposal bytes off the controller heap and cancels a producer
// that exceeds the patch limit instead of parsing a valid-looking prefix.
type spool struct {
	file   *os.File
	cancel context.CancelFunc
	bytes  int
	err    error
}

func (w *spool) Write(p []byte) (int, error) {
	if len(p) > 16<<20-w.bytes {
		w.err = errors.New("proposal exceeds 16 MiB")
		w.cancel()
		return 0, w.err
	}
	n, err := w.file.Write(p)
	w.bytes += n
	if err != nil {
		w.err = err
		w.cancel()
	}
	return n, err
}

// Propose always starts from a fresh copy. Commands either emit a Git patch
// on stdout or write files in place. Never parse a patch after a failed exit.
func (c Command) Propose(ctx context.Context, s *workspace.Session, request Request) (Proposal, error) {
	var p Proposal
	if len(c.Argv) == 0 {
		return p, errors.New("expected a proposer command")
	}
	dir, clean, err := s.Checkout(ctx, s.BaseTree)
	if err != nil {
		return p, err
	}
	defer clean()
	input, err := json.Marshal(request)
	if err != nil {
		return p, err
	}
	child, cancel := context.WithTimeout(ctx, c.Timeout)
	defer cancel()
	cmd := exec.Command(c.Argv[0], c.Argv[1:]...)
	cmd.WaitDelay = 500 * time.Millisecond
	cmd.Dir = dir
	cmd.Env = runner.Environment(dir, c.PassEnv)
	cmd.Stdin = bytes.NewReader(append(input, '\n'))
	stderr := stream.New(4096)
	cmd.Stderr = stderr
	var output spool
	if !c.Files {
		tmp, err := s.Dir()
		if err != nil {
			return p, err
		}
		defer os.RemoveAll(tmp)
		f, err := os.CreateTemp(tmp, "proposal-")
		if err != nil {
			return p, err
		}
		defer f.Close()
		output = spool{file: f, cancel: cancel}
		cmd.Stdout = &output
	}
	err = runner.Run(child, cmd)
	if output.err != nil {
		return p, output.err
	}
	if err != nil {
		return p, fmt.Errorf("proposer: %w: %s", err, stderr.Summary().Tail)
	}
	if c.Files {
		p.Tree, err = s.Capture(ctx, dir, s.BaseTree)
		return p, err
	}
	if _, err = output.file.Seek(0, 0); err != nil {
		return p, err
	}
	p.Tree, err = s.Apply(ctx, s.BaseTree, output.file)
	if err != nil {
		var exit *exec.ExitError
		if errors.As(err, &exit) {
			p.Problem = "patch did not apply to base: " + err.Error()
			return p, nil
		}
		return p, err
	}
	return p, nil
}
