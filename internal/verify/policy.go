package verify

import (
	"fmt"

	"bolt.local/bh/internal/workspace"
)

type Policy struct {
	Allow    []string `json:"allow,omitempty"`
	Protect  []string `json:"protect,omitempty"`
	MaxFiles int      `json:"max_files,omitempty"`
	MaxLines int      `json:"max_lines,omitempty"`
	NoBinary bool     `json:"no_binary,omitempty"`
	NoDelete bool     `json:"no_delete,omitempty"`
}

func (p Policy) validate() error {
	if p.MaxFiles < 0 || p.MaxLines < 0 {
		return fmt.Errorf("max_files and max_lines must be nonnegative")
	}
	if p.Allow != nil && len(p.Allow) == 0 {
		return fmt.Errorf("allow must contain at least one pattern")
	}
	return ValidatePatterns(p.Allow, p.Protect)
}

// violations evaluates both sides of a rename because Changes represents it
// as a deletion and an addition. A protected path wins over an allow rule.
func (p Policy) violations(changes []workspace.Change) []string {
	var problems []string
	if p.MaxFiles > 0 && len(changes) > p.MaxFiles {
		problems = append(problems, fmt.Sprintf("%d changed files exceed limit %d", len(changes), p.MaxFiles))
	}
	total := 0
	for _, change := range changes {
		total += change.Added + change.Deleted
		if len(problems) >= 10 {
			continue
		}
		switch {
		case matches(p.Protect, change.Path):
			problems = append(problems, "protected path: "+change.Path)
		case len(p.Allow) > 0 && !matches(p.Allow, change.Path):
			problems = append(problems, "outside allowed paths: "+change.Path)
		case p.NoBinary && change.Binary:
			problems = append(problems, "binary change denied: "+change.Path)
		case p.NoDelete && change.Kind == "D":
			problems = append(problems, "deletion denied: "+change.Path)
		}
	}
	if p.MaxLines > 0 && total > p.MaxLines {
		problems = append(problems, fmt.Sprintf("%d added and deleted lines exceed limit %d", total, p.MaxLines))
	}
	return problems
}

func (p Plan) HasFinal() bool {
	for _, c := range p.Checks {
		if c.Kind == "final" {
			return true
		}
	}
	return false
}
