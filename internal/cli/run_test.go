package cli

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"

	"bolt.local/bh/internal/agent"
	"bolt.local/bh/internal/verify"
)

func runArgs(t *testing.T, dir, out string) []string {
	t.Helper()
	p := verify.Plan{Version: 1, Policy: verify.Policy{Allow: []string{"flag.txt"}, MaxFiles: 1}, Checks: []verify.Check{{Name: "suite", Kind: "final", Argv: probe("fixed")}}}
	return []string{"run", "--json", "--repo", dir, "--task", "Fix the flag", "--plan", savePlan(t, p), "--out", out}
}

type fixtureTransport struct{ http.Handler }

func (f fixtureTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	rec := httptest.NewRecorder()
	f.ServeHTTP(rec, r)
	return rec.Result(), nil
}
func TestModelLoop(t *testing.T) {
	dir := repo(t)
	write(t, filepath.Join(dir, "private.txt"), "DO NOT SEND")
	out := filepath.Join(t.TempDir(), "fix.patch")
	t.Setenv("BH_EXAMPLE_KEY", "example-test-secret")
	var attempts atomic.Int32
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := attempts.Add(1)
		if r.Method != "POST" || r.Header.Get("Authorization") != "Bearer example-test-secret" {
			t.Error("wrong request")
		}
		b, err := io.ReadAll(r.Body)
		if err != nil || strings.Contains(string(b), "DO NOT SEND") || strings.Contains(string(b), "example-test-secret") || strings.Contains(string(b), "BUG: original flag") {
			t.Error("unexpected request data")
		}
		if n == 2 && (!strings.Contains(string(b), "suite fail") || !strings.Contains(string(b), "previous_rejected_edits")) {
			t.Error("second request missing feedback")
		}
		after := "wrong"
		if n == 2 {
			after = "fixed"
		}
		content := fmt.Sprintf(`{"edits":[{"path":"flag.txt","before":"bug","after":"%s"}]}`, after)
		fmt.Fprintf(w, `{"choices":[{"message":{"content":%q},"finish_reason":"stop"}],"usage":{"prompt_tokens":32,"completion_tokens":12,"prompt_tokens_details":{"cached_tokens":6}}}`, content)
	})
	endpoint := "http://127.0.0.1/v1/chat/completions"
	if os.Getenv("BH_TEST_LISTEN") == "1" {
		server := httptest.NewServer(handler)
		defer server.Close()
		endpoint = server.URL
	} else {
		old := http.DefaultTransport
		http.DefaultTransport = fixtureTransport{handler}
		t.Cleanup(func() { http.DefaultTransport = old })
	}
	args := append(runArgs(t, dir, out), "--endpoint", endpoint, "--model", "fixture", "--api-key-env", "BH_EXAMPLE_KEY", "--file", "flag.txt")
	code, text, stderr := invoke(args...)
	var result agent.Result
	if err := json.Unmarshal([]byte(text), &result); code != 0 || err != nil || stderr != "" || result.Status != "verified" || result.FirstVerifiedMS == nil || len(result.Attempts) != 2 || result.Attempts[0].Status != "failed" || result.Attempts[1].Usage.CachedTokens != 6 || result.Usage.InputTokens != 64 || result.Usage.CachedTokens != 12 || attempts.Load() != 2 {
		t.Fatal(code, err, text, stderr)
	}
	if bytes, err := os.ReadFile(out); err != nil || !strings.Contains(string(bytes), "+fixed") {
		t.Fatal(err, string(bytes))
	}
	if code, _, _ := invoke(args...); code != 2 || attempts.Load() != 2 {
		t.Error("overwrite was not blocked before model call")
	}
	if code, _, _ := invoke(append([]string{"check", "--repo", dir, "--patch", out, "--"}, probe("fixed")...)...); code != 0 {
		t.Error("export failed independent recheck")
	}
}

func TestAdapter(t *testing.T) {
	if len(os.Args) < 4 || os.Args[2] != "--" {
		return
	}
	var r agent.Request
	if json.NewDecoder(os.Stdin).Decode(&r) != nil || r.Attempt == 0 || r.Task == "" {
		os.Exit(10)
	}
	switch os.Args[3] {
	case "patch":
		fmt.Print("diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-bug\n+fixed\n")
	case "files", "repeat":
		data := "wrong\n"
		if os.Args[3] == "files" && r.Feedback != "" {
			data = "fixed\n"
		}
		if err := os.WriteFile("flag.txt", []byte(data), 0600); err != nil {
			os.Exit(11)
		}
	case "bad":
		fmt.Print("this is not a Git patch")
	}
	os.Exit(0)
}
func TestLocalLoop(t *testing.T) {
	dir := repo(t)
	write(t, filepath.Join(dir, "flag.txt"), "local dirty data\n")
	for _, tc := range []struct {
		action, mode, status string
		code, count          int
	}{
		{"patch", "patch", "verified", 0, 1}, {"files", "files", "verified", 0, 2}, {"repeat", "files", "stalled", 1, 2}, {"bad", "patch", "failed", 1, 3},
	} {
		t.Run(tc.action, func(t *testing.T) {
			out := filepath.Join(t.TempDir(), "fix.diff")
			args := append(runArgs(t, dir, out), "--agent-mode", tc.mode, "--", os.Args[0], "-test.run=^TestAdapter$", "--", tc.action)
			code, text, stderr := invoke(args...)
			var result agent.Result
			if err := json.Unmarshal([]byte(text), &result); code != tc.code || err != nil || stderr != "" || result.Status != tc.status || len(result.Attempts) != tc.count {
				t.Fatal(code, err, text, stderr)
			}
			if _, err := os.Stat(out); (err == nil) != (code == 0) {
				t.Errorf("unexpected export status %v", err)
			}
			if data, _ := os.ReadFile(filepath.Join(dir, "flag.txt")); string(data) != "local dirty data\n" {
				t.Fatal("live file changed")
			}
		})
	}
}

func TestStreamStopsBeforeUnsafeOutput(t *testing.T) {
	dir := repo(t)
	old := http.DefaultTransport
	t.Cleanup(func() { http.DefaultTransport = old })
	for _, mode := range []string{"truncated", "missing-after", "valid"} {
		t.Run(mode, func(t *testing.T) {
			out := filepath.Join(t.TempDir(), "stream.patch")
			http.DefaultTransport = fixtureTransport{http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				b, _ := io.ReadAll(r.Body)
				if !strings.Contains(string(b), `"stream":true`) {
					t.Error("missing stream flag")
				}
				content := `{"edits":[{"path":"flag.txt","before":"bug","after":"fixed"}]}`
				if mode == "missing-after" {
					content = `{"edits":[{"path":"flag.txt","before":"bug"}]}`
				}
				fmt.Fprintf(w, "data: {\"choices\":[{\"delta\":{\"content\":%q},\"finish_reason\":\"stop\"}]}\n\n", content)
				if mode != "truncated" {
					fmt.Fprint(w, "data: [DONE]\n\n")
				}
			})}
			args := append(runArgs(t, dir, out), "--model", "fixture", "--file", "flag.txt", "--stream", "--attempts", "1")
			code, stdout, stderr := invoke(args...)
			var r agent.Result
			if err := json.Unmarshal([]byte(stdout), &r); err != nil || !strings.Contains(stderr, "edits") {
				t.Fatal(err, stdout, stderr)
			}
			_, err := os.Stat(out)
			if mode == "valid" {
				if code != 0 || err != nil || r.Attempts[0].DisplayUS == nil {
					t.Fatal(code, err, stdout)
				}
			} else if code == 0 || !os.IsNotExist(err) || r.Report != nil {
				t.Fatalf("unverified output: %d %v %s", code, err, stdout)
			}
		})
	}
}
