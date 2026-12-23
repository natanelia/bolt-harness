package cli

import (
	"context"
	"errors"
	"fmt"
	"os"
	"time"

	"bolt.local/bh/internal/edit"
	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
)

const editHelp = `Usage: bh edit --recipe FILE --out NEW.patch [--plan FILE] [-- command arg...]

Expand a reviewed go.rename-call or json.set-string recipe against --base.
Export only after a fresh final check passes. The destination must be new
and outside the working tree. Project commands run with your host access.
`

func (a *app) edit(ctx context.Context, args []string) (int, error) {
	f := a.flags("edit", editHelp)
	var c common
	a.addCommon(f, &c)
	recipe := f.String("recipe", "", "trusted JSON operation")
	out := f.String("out", "", "new output patch outside the repository")
	argv, err := trailing(f, args)
	if err != nil {
		return 2, err
	}
	plan, err := c.load(argv)
	if err != nil {
		return 2, err
	}
	if !plan.HasFinal() {
		return 2, errors.New("edit requires a final check in --plan or a command after --")
	}
	if *recipe == "" {
		return 2, errors.New("expected --recipe FILE")
	}
	file, err := os.Open(*recipe)
	if err != nil {
		return 2, err
	}
	defer file.Close()
	var op edit.Recipe
	if err = verify.Decode(file, &op, "from", "to"); err != nil {
		return 2, fmt.Errorf("read recipe: %w", err)
	}
	started := time.Now()
	s, err := workspace.Open(ctx, c.repo, c.base)
	if err != nil {
		return 2, err
	}
	defer s.Close()
	dest, err := s.Destination(*out)
	if err != nil {
		return 2, err
	}
	tree, err := op.Apply(ctx, s)
	if err != nil {
		return 2, err
	}
	r, err := verify.Evaluate(ctx, verify.Request{Started: started, Session: s, Mode: "edit", Tree: tree, Plan: plan, Options: c.opts, RequireVerified: true})
	if err != nil {
		return 2, err
	}
	if r.Status == "verified" {
		r.Patch, err = s.Export(ctx, r.Tree, dest)
		if err != nil {
			return 2, err
		}
	}
	return r.ExitCode(), a.render(r)
}
