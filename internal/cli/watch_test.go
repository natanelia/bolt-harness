package cli

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"bolt.local/bh/internal/verify"
)

func TestWatchDiscardsSupersededRuns(t *testing.T) {
	var buf bytes.Buffer
	a := app{out: &buf, json: true}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	started := make(chan struct{})
	changes := make(chan changeEvent, 2)
	changes <- changeEvent{}
	go func() {
		select {
		case <-ctx.Done():
		case <-started:
			changes <- changeEvent{}
		}
	}()
	var calls atomic.Int32
	worker := func(ctx context.Context, last string) (verify.Report, error) {
		if calls.Add(1) == 1 {
			close(started)
			<-ctx.Done()
			return verify.Report{Status: "verified", Tree: "obsolete"}, nil
		}
		return verify.Report{Status: "failed", Tree: "latest"}, nil
	}
	code, err := a.watchLoop(ctx, changes, nil, 1, worker)
	if code != 1 || err != nil || calls.Load() != 2 || strings.Contains(buf.String(), "obsolete") || !strings.Contains(buf.String(), "latest") {
		t.Fatal(code, err, buf.String())
	}
}

func TestWatchOnce(t *testing.T) {
	code, out, stderr := invoke("watch", "--repo", repo(t), "--json", "--max-runs", "1")
	var r verify.Report
	if err := json.Unmarshal([]byte(out), &r); err != nil || code != 0 || r.Mode != "watch" || r.Status != "checked" || stderr != "" {
		t.Fatal(code, err, out, stderr)
	}
}
