package runner

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func helper(args ...string) []string {
	return append([]string{os.Args[0], "-test.run=^TestHelper$", "--"}, args...)
}
func TestHelper(t *testing.T) {
	if len(os.Args) < 4 || os.Args[2] != "--" {
		return
	}
	switch os.Args[3] {
	case "flood":
		p := strings.Repeat("x", 65536)
		for i := 0; i < 256; i++ {
			fmt.Print(p)
			fmt.Fprint(os.Stderr, p)
		}
		fmt.Print("END")
		fmt.Fprint(os.Stderr, "ERR")
		os.Exit(7)
	case "env":
		fmt.Print(os.Getenv("BH_PRIVATE_TEST") + ":" + os.Getenv("BH_PUBLIC_TEST"))
		os.Exit(0)
	case "child":
		a := helper("delayed")
		cmd := exec.Command(a[0], a[1:]...)
		if err := cmd.Start(); err != nil {
			panic(err)
		}
		fmt.Print("ready")
		time.Sleep(15 * time.Second)
	case "delayed":
		time.Sleep(2 * time.Second)
		_ = os.WriteFile("leaked", []byte("oops"), 0600)
		os.Exit(0)
	}
}

func TestFlood(t *testing.T) {
	r := Check(context.Background(), t.TempDir(), helper("flood"), nil, 30*time.Second, 4096)
	if r.Status != "fail" || r.ExitCode != 7 || r.Stdout.Bytes != 16<<20+3 || r.Stderr.Bytes != 16<<20+3 || !r.Stdout.Truncated || len(r.Stdout.Tail) != 4096 || !strings.HasSuffix(r.Stdout.Tail, "END") || !strings.HasSuffix(r.Stderr.Tail, "ERR") {
		t.Fatalf("%+v", r)
	}
}
func TestEnv(t *testing.T) {
	t.Setenv("BH_PRIVATE_TEST", "hidden")
	t.Setenv("BH_PUBLIC_TEST", "visible")
	r := Check(context.Background(), t.TempDir(), helper("env"), []string{"BH_PUBLIC_TEST"}, 10*time.Second, 1024)
	if r.Status != "pass" || r.Stdout.Tail != ":visible" {
		t.Fatalf("%+v", r)
	}
}
func TestTimeoutTree(t *testing.T) {
	t.Parallel()
	dir := t.TempDir()
	r := Check(context.Background(), dir, helper("child"), nil, 1200*time.Millisecond, 1024)
	if r.Status != "timeout" || !strings.Contains(r.Stdout.Tail, "ready") {
		t.Fatalf("%+v", r)
	}
	time.Sleep(2200 * time.Millisecond)
	if _, err := os.Stat(filepath.Join(dir, "leaked")); !os.IsNotExist(err) {
		t.Fatal("descendant outlived timeout")
	}
}
func TestMissingExecutable(t *testing.T) {
	r := Check(context.Background(), t.TempDir(), []string{"not-a-real-bh-tool-xyz"}, nil, time.Second, 1024)
	if r.Status != "error" || r.ExitCode != -1 {
		t.Fatalf("%+v", r)
	}
}
