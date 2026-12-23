package cli

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"time"

	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
)

// demoProbe runs as a child of the real verifier in the disposable fixture.
func (a *app) demoProbe(args []string) (int, error) {
	if len(args) != 1 || (args[0] != "coupon" && args[0] != "suite") {
		return 2, errors.New("invalid demo check")
	}
	var limits struct{ Floor, Ceiling int }
	data, err := os.ReadFile("limits.json")
	if err != nil {
		return 2, err
	}
	if err = json.Unmarshal(data, &limits); err != nil {
		return 2, err
	}
	total := func(price, coupon int) int { return max(limits.Floor, min(limits.Ceiling, price-coupon)) }
	if got := total(300, 500); got != 0 {
		fmt.Fprintf(a.err, "coupon exceeds price: got %d cents, want 0\n", got)
		return 1, nil
	}
	if args[0] == "suite" {
		if got := total(800, 200); got != 600 {
			fmt.Fprintf(a.err, "ordinary sale: got %d cents, want 600\n", got)
			return 1, nil
		}
		if got := total(13000, 100); got != 10000 {
			fmt.Fprintf(a.err, "maximum: got %d cents, want 10000\n", got)
			return 1, nil
		}
	}
	return 0, nil
}

func (a *app) demo(ctx context.Context, args []string) (int, error) {
	f := a.flags("demo", "Usage: bh demo [--json]\n\nCompare two checkout fixes in a throwaway repository. Requires Git only.\n")
	if err := f.Parse(args); err != nil {
		return 2, err
	}
	if f.NArg() != 0 {
		return 2, errors.New("demo takes no positional arguments")
	}
	exe, err := os.Executable()
	if err != nil {
		return 2, err
	}
	root, clean, err := workspace.Fixture(ctx)
	if err != nil {
		return 2, err
	}
	defer clean()
	s, err := workspace.Open(ctx, root, "HEAD")
	if err != nil {
		return 2, err
	}
	defer s.Close()
	plan := verify.Plan{Version: 1, Policy: verify.Policy{Allow: []string{"limits.json"}, MaxFiles: 1}, Checks: []verify.Check{
		{Name: "oversized-coupon", Kind: "witness", Argv: []string{exe, "_demo", "coupon"}, FailureExit: 1, FailureContains: "coupon exceeds price: got -200 cents"},
		{Name: "checkout-suite", Kind: "final", Argv: []string{exe, "_demo", "suite"}},
	}}
	options := verify.Options{Jobs: 2, BudgetMiB: 512, Timeout: 10 * time.Second, TailBytes: 4096}
	reports := []verify.Report{}
	if !a.json {
		fmt.Fprintln(a.out, "Checkout demo  ·  A coupon must never make a total negative.")
	}
	for i, ceiling := range []int{0, 10000} {
		if !a.json {
			title := "1 / 2   Force every total to zero"
			if i == 1 {
				title = "2 / 2   Fix the floor and preserve the ceiling"
			}
			fmt.Fprintln(a.out, "\n"+a.paint("1", title))
		}
		patch := fmt.Sprintf("diff --git a/limits.json b/limits.json\n--- a/limits.json\n+++ b/limits.json\n@@ -1 +1 @@\n-{\"floor\":-500,\"ceiling\":10000}\n+{\"floor\":0,\"ceiling\":%d}\n", ceiling)
		tree, err := s.Apply(ctx, s.BaseTree, strings.NewReader(patch))
		if err != nil {
			return 2, err
		}
		r, err := verify.Evaluate(ctx, verify.Request{Session: s, Tree: tree, Mode: "demo", Plan: plan, Options: options})
		if err != nil {
			return 2, err
		}
		reports = append(reports, r)
		if !a.json {
			if err = a.render(r); err != nil {
				return 2, err
			}
		}
	}
	ok := reports[0].Status == "failed" && reports[0].Checks[0].Status == "pass" && reports[0].Checks[1].Status == "fail" && reports[1].Status == "verified"
	status, code := "pass", 0
	if !ok {
		status, code = "error", 2
	}
	if a.json {
		return code, a.encode(map[string]any{"version": 1, "status": status, "candidates": reports})
	}
	if !ok {
		return 2, errors.New("demo did not produce the expected outcomes")
	}
	fmt.Fprintln(a.out, "\nBoth fixes passed the coupon test. Only the second preserved normal sales.")
	return 0, nil
}
