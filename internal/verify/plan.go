// Package verify evaluates immutable candidate trees against a developer-owned plan.
package verify

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"path"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
)

type Plan struct {
	Policy  Policy  `json:"policy,omitempty"`
	Version int     `json:"version"`
	Checks  []Check `json:"checks"`
}

type Check struct {
	Name            string   `json:"name"`
	Kind            string   `json:"kind"`
	Argv            []string `json:"argv"`
	Paths           []string `json:"paths,omitempty"`
	Inputs          []string `json:"inputs,omitempty"`
	MemoryMiB       int      `json:"memory_mib,omitempty"`
	Timeout         string   `json:"timeout,omitempty"`
	FailureExit     int      `json:"failure_exit,omitempty"`
	FailureContains string   `json:"failure_contains,omitempty"`
}

// Decode rejects duplicate keys as well as unknown fields. A reviewer and the
// runner should never see two different commands in the same object.
func Decode(r io.Reader, dst any, required ...string) error {
	const limit = 1 << 20
	b, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil {
		return err
	}
	if len(b) > limit || !utf8.Valid(b) {
		return errors.New("configuration must be UTF-8 and at most 1 MiB")
	}
	d := json.NewDecoder(bytes.NewReader(b))
	if err := uniqueKeys(d, 0); err != nil {
		return err
	}
	if _, err := d.Token(); err != io.EOF {
		return errors.New("expected one JSON value")
	}
	if len(required) > 0 {
		var obj map[string]json.RawMessage
		if err := json.Unmarshal(b, &obj); err != nil {
			return err
		}
		for _, field := range required {
			if obj[field] == nil {
				return fmt.Errorf("missing field %q", field)
			}
		}
	}
	d = json.NewDecoder(bytes.NewReader(b))
	d.DisallowUnknownFields()
	return d.Decode(dst)
}

func uniqueKeys(d *json.Decoder, depth int) error {
	if depth > 32 {
		return errors.New("JSON nested too deeply")
	}
	token, err := d.Token()
	if err != nil {
		return err
	}
	switch token {
	case nil:
		return errors.New("JSON null is not a configuration value")
	case json.Delim('{'):
		seen := map[string]bool{}
		for d.More() {
			k, err := d.Token()
			if err != nil {
				return err
			}
			name, ok := k.(string)
			if !ok || name != strings.ToLower(name) {
				return fmt.Errorf("expected lowercase field, got %v", k)
			}
			if seen[name] {
				return fmt.Errorf("duplicate JSON field %q", name)
			}
			seen[name] = true
			if err = uniqueKeys(d, depth+1); err != nil {
				return err
			}
		}
		_, err = d.Token()
	case json.Delim('['):
		for d.More() {
			if err = uniqueKeys(d, depth+1); err != nil {
				return err
			}
		}
		_, err = d.Token()
	}
	return err
}

func Fingerprint(v any) string {
	b, err := json.Marshal(v)
	if err != nil {
		panic(err)
	} // internal, JSON-safe structures only
	return fmt.Sprintf("%x", sha256.Sum256(b))
}

var identifier = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$`)
var envName = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*$`)

type Options struct {
	Jobs      int
	BudgetMiB int
	Timeout   time.Duration
	TailBytes int
	Compare   bool
	PassEnv   []string
	State     string
	Progress  func(Event)
}
type Event struct {
	Name   string
	Stage  string
	Detail string
}

func (o Options) Validate() error {
	if o.Jobs < 1 || o.Jobs > 32 {
		return errors.New("jobs must be between 1 and 32")
	}
	if o.BudgetMiB < 1 || o.BudgetMiB > 1<<24 {
		return errors.New("budget-mib must be between 1 and 16777216")
	}
	if o.Timeout <= 0 || o.Timeout > 24*time.Hour {
		return errors.New("timeout must be positive and at most 24h")
	}
	if o.TailBytes < 1024 || o.TailBytes > 64<<10 {
		return errors.New("tail-bytes must be between 1024 and 65536")
	}
	for _, key := range o.PassEnv {
		if !envName.MatchString(key) || strings.HasPrefix(strings.ToUpper(key), "GIT_") {
			return fmt.Errorf("invalid environment variable %q", key)
		}
	}
	return nil
}

func (p Plan) Validate(o Options) error {
	if err := o.Validate(); err != nil {
		return err
	}
	if p.Version != 1 {
		return errors.New("expected plan version 1")
	}
	if err := p.Policy.validate(); err != nil {
		return err
	}
	if len(p.Checks) > 128 {
		return errors.New("a plan can contain up to 128 checks")
	}
	seen := map[string]bool{}
	for _, c := range p.Checks {
		if !identifier.MatchString(c.Name) || seen[c.Name] {
			return fmt.Errorf("invalid or duplicate check name %q", c.Name)
		}
		seen[c.Name] = true
		if err := c.validate(o); err != nil {
			return fmt.Errorf("%s: %w", c.Name, err)
		}
	}
	return nil
}

func (c Check) weight() int {
	if c.MemoryMiB == 0 {
		return 256
	}
	return c.MemoryMiB
}
func (c Check) timeout(maximum time.Duration) time.Duration {
	if c.Timeout == "" {
		return maximum
	}
	v, _ := time.ParseDuration(c.Timeout)
	return min(v, maximum)
}

func (c Check) validate(o Options) error {
	if len(c.Argv) == 0 || strings.TrimSpace(c.Argv[0]) == "" {
		return errors.New("expected a command in argv")
	}
	for _, arg := range c.Argv {
		if strings.ContainsRune(arg, 0) {
			return errors.New("NUL in argv")
		}
	}
	if c.weight() < 1 || c.weight() > o.BudgetMiB {
		return fmt.Errorf("request for %d MiB cannot fit in %d MiB budget", c.weight(), o.BudgetMiB)
	}
	if c.Timeout != "" {
		if d, err := time.ParseDuration(c.Timeout); err != nil || d <= 0 {
			return fmt.Errorf("invalid timeout %q", c.Timeout)
		}
	}
	switch c.Kind {
	case "quick", "final":
		if c.FailureContains != "" || c.FailureExit != 0 {
			return errors.New("only a witness can specify expected failure")
		}
	case "witness":
		if c.FailureExit < 1 || c.FailureExit > 125 || strings.TrimSpace(c.FailureContains) == "" || len(c.FailureContains) > o.TailBytes {
			return errors.New("witness requires failure_exit (1–125) and a failure_contains marker that fits the output tail")
		}
	default:
		return errors.New("kind must be quick, final or witness")
	}
	if c.Kind != "quick" && (len(c.Paths) > 0 || len(c.Inputs) > 0) {
		return errors.New("only quick checks may set paths or reuse inputs")
	}
	return ValidatePatterns(c.Paths, c.Inputs)
}

func ValidatePatterns(groups ...[]string) error {
	for _, patterns := range groups {
		for _, p := range patterns {
			if p == "" || len(p) > 512 || path.Clean(p) != p || strings.HasPrefix(p, "/") || strings.HasPrefix(p, "../") || p == ".." || strings.Contains(p, "\\") {
				return fmt.Errorf("invalid path pattern %q", p)
			}
			for _, part := range strings.Split(p, "/") {
				if part == "**" {
					continue
				}
				if _, err := path.Match(part, ""); err != nil || strings.Contains(part, "**") {
					return fmt.Errorf("invalid glob %q", p)
				}
			}
		}
	}
	return nil
}

// Match uses slash-separated repo paths. ** is a complete segment matching
// zero or more directories. Remember the last wildcard to avoid recursion.
func Match(pattern, name string) bool {
	p, n := strings.Split(pattern, "/"), strings.Split(name, "/")
	i, j, star, start := 0, 0, -1, 0
	for j < len(n) {
		if i < len(p) && p[i] == "**" {
			star, start = i, j
			i++
			continue
		}
		if i < len(p) {
			if ok, _ := path.Match(p[i], n[j]); ok {
				i++
				j++
				continue
			}
		}
		if star < 0 {
			return false
		}
		start++
		i, j = star+1, start
	}
	for i < len(p) && p[i] == "**" {
		i++
	}
	return i == len(p)
}

func matches(patterns []string, name string) bool {
	for _, p := range patterns {
		if Match(p, name) {
			return true
		}
	}
	return false
}
