package agent

import (
	"testing"
)

func TestExpand(t *testing.T) {
	input := []source{{"src/a", "first second banana"}}
	ok := []replacement{{"src/a", "second", "middle"}, {"src/a", "first", "A"}}
	out, err := expand(input, ok)
	if err != nil || out["src/a"] != "A middle banana" {
		t.Fatal(out, err)
	}
	for _, edits := range [][]replacement{
		nil, {{"src/b", "first", "new"}}, {{"src/a", "ana", "new"}}, {{"src/a", "first", "new"}, {"src/a", "st second", "new"}}, {{"src/a", "first", "first"}}, {{"src/a", "", "new"}}, {{"src/a", "absent", "text"}},
	} {
		if _, err = expand(input, edits); err == nil {
			t.Fatal("accepted", edits)
		}
	}
}
func TestEndpoint(t *testing.T) {
	m := Model{Name: "local", Files: []string{"a"}, MaxTokens: 512}
	for _, u := range []string{"https://example.org/v1/chat/completions", "http://localhost:8000/", "http://127.0.0.1:1000", "http://[::1]/api"} {
		m.Endpoint = u
		if err := m.Validate(); err != nil {
			t.Fatal(err)
		}
	}
	for _, u := range []string{"http://example.org", "file:///a", "https://user:pass@example.org", "https://example.org?token=secret", "http://localhost.example.org/"} {
		m.Endpoint = u
		if err := m.Validate(); err == nil {
			t.Fatal("accepted", u)
		}
	}
}
