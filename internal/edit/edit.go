// Package edit expands declarative, count-guarded operations on a private copy.
// Recipes are data. They never contain executable code or select a checker.
package edit

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"

	"bolt.local/bh/internal/verify"
	"bolt.local/bh/internal/workspace"
)

type Recipe struct {
	Version   int      `json:"version"`
	Operation string   `json:"operation"`
	Paths     []string `json:"paths"`
	Import    string   `json:"import,omitempty"`
	Pointer   string   `json:"pointer,omitempty"`
	From      string   `json:"from"`
	To        string   `json:"to"`
	Expect    int      `json:"expect"`
}

func (r Recipe) Validate() error {
	if r.Version != 1 || r.Expect <= 0 || len(r.Paths) == 0 || r.From == r.To {
		return errors.New("recipe needs version 1, paths, different from/to values and a positive expect count")
	}
	if err := verify.ValidatePatterns(r.Paths); err != nil {
		return err
	}
	switch r.Operation {
	case "go.rename-call":
		if r.Import == "" || r.Pointer != "" || !token.IsIdentifier(r.From) || !token.IsIdentifier(r.To) || !ast.IsExported(r.From) || !ast.IsExported(r.To) {
			return errors.New("go.rename-call needs an import path and exported Go names")
		}
	case "json.set-string":
		if r.Import != "" || !strings.HasPrefix(r.Pointer, "/") {
			return errors.New("json.set-string needs a non-root JSON pointer")
		}
		for i := 0; i < len(r.Pointer); i++ {
			if r.Pointer[i] == '~' && (i+1 == len(r.Pointer) || !strings.ContainsRune("01", rune(r.Pointer[i+1]))) {
				return errors.New("invalid JSON pointer escape")
			}
		}
	default:
		return fmt.Errorf("unsupported operation %q", r.Operation)
	}
	return nil
}

const maxFile = 4 << 20

// Apply aborts the entire operation on count drift. The source is always the
// pinned commit, never dirty files from the developer's working directory.
func (r Recipe) Apply(ctx context.Context, s *workspace.Session) (string, error) {
	if err := r.Validate(); err != nil {
		return "", err
	}
	dir, clean, err := s.Checkout(ctx, s.BaseTree)
	if err != nil {
		return "", err
	}
	defer clean()
	changed := make(map[string]bool)
	total := 0
	err = filepath.WalkDir(dir, func(file string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if err = ctx.Err(); err != nil {
			return err
		}
		if !entry.Type().IsRegular() {
			return nil
		}
		rel, err := filepath.Rel(dir, file)
		if err != nil {
			return err
		}
		name := filepath.ToSlash(rel)
		for _, pattern := range r.Paths {
			if !verify.Match(pattern, name) {
				continue
			}
			info, err := entry.Info()
			if err != nil {
				return err
			}
			if info.Size() > maxFile {
				return fmt.Errorf("%s exceeds 4 MiB edit limit", name)
			}
			data, err := os.ReadFile(file)
			if err != nil {
				return err
			}
			var result []byte
			var n int
			switch r.Operation {
			case "go.rename-call":
				result, n, err = r.goCalls(data)
			case "json.set-string":
				result, n, err = r.jsonString(data)
			}
			if err != nil {
				return fmt.Errorf("%s: %w", name, err)
			}
			if n == 0 {
				return nil
			}
			if err = os.WriteFile(file, result, info.Mode().Perm()); err != nil {
				return err
			}
			total += n
			changed[name] = true
			break
		}
		return nil
	})
	if err != nil {
		return "", err
	}
	if total != r.Expect {
		return "", fmt.Errorf("recipe expected %d matches, found %d; no patch exported", r.Expect, total)
	}
	tree, err := s.Capture(ctx, dir, s.BaseTree)
	if err != nil {
		return "", err
	}
	changes, err := s.Changes(ctx, s.BaseTree, tree)
	if err != nil {
		return "", err
	}
	for _, c := range changes {
		if !changed[c.Path] || c.Kind != "M" || c.NewMode != c.OldMode {
			return "", fmt.Errorf("unexpected change in %q during recipe", c.Path)
		}
		delete(changed, c.Path)
	}
	if len(changed) != 0 {
		return "", errors.New("one or more edits were lost during Git normalization")
	}
	return tree, nil
}

// goCalls changes only the identifier token of a direct call through the
// requested import. Local shadowing, docs, function values and literals stay put.
func (r Recipe) goCalls(data []byte) ([]byte, int, error) {
	files := token.NewFileSet()
	f, err := parser.ParseFile(files, "", data, parser.ParseComments)
	if err != nil {
		return nil, 0, err
	}
	if ast.IsGenerated(f) {
		return data, 0, nil
	}
	names := map[string]bool{}
	for _, imp := range f.Imports {
		pkg, err := strconv.Unquote(imp.Path.Value)
		if err != nil || pkg != r.Import {
			continue
		}
		name := path.Base(pkg)
		if imp.Name != nil {
			name = imp.Name.Name
		}
		if name == "." {
			return nil, 0, errors.New("dot imports are ambiguous")
		}
		if name != "_" {
			names[name] = true
		}
	}
	if len(names) == 0 {
		return data, 0, nil
	}
	var b bytes.Buffer
	pos, n := 0, 0
	ast.Inspect(f, func(node ast.Node) bool {
		call, ok := node.(*ast.CallExpr)
		if !ok {
			return true
		}
		fn := ast.Unparen(call.Fun)
		switch x := fn.(type) {
		case *ast.IndexExpr:
			fn = ast.Unparen(x.X)
		case *ast.IndexListExpr:
			fn = ast.Unparen(x.X)
		}
		sel, ok := fn.(*ast.SelectorExpr)
		if !ok || sel.Sel.Name != r.From {
			return true
		}
		id, ok := ast.Unparen(sel.X).(*ast.Ident)
		if !ok || id.Obj != nil || !names[id.Name] {
			return true
		}
		offset := files.PositionFor(sel.Sel.Pos(), false).Offset
		b.Write(data[pos:offset])
		b.WriteString(r.To)
		pos = offset + len(r.From)
		n++
		return true
	})
	if n == 0 {
		return data, 0, nil
	}
	b.Write(data[pos:])
	return b.Bytes(), n, nil
}
