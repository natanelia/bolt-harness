package workspace

import (
	"context"
	"os"
	"path/filepath"
)

// Fixture creates a self-contained demo repository without global Git hooks,
// templates, signing requirements or a configured author identity.
func Fixture(ctx context.Context) (string, func(), error) {
	dir, err := os.MkdirTemp("", "bh-demo-")
	if err != nil {
		return "", nil, err
	}
	cleanup := func() { _ = os.RemoveAll(dir) }
	g := newGit(dir)
	if err = g.run(ctx, nil, nil, "init", "-q", "--template="); err == nil {
		err = os.WriteFile(filepath.Join(dir, "limits.json"), []byte("{\"floor\":-500,\"ceiling\":10000}\n"), 0600)
	}
	if err == nil {
		err = g.run(ctx, nil, nil, "add", "limits.json")
	}
	if err == nil {
		err = g.run(ctx, nil, nil, "-c", "user.name=Bolt Demo", "-c", "user.email=demo@example.invalid", "commit", "-qm", "Start checkout demo")
	}
	if err != nil {
		cleanup()
		return "", nil, err
	}
	return dir, cleanup, nil
}
