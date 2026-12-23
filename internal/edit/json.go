package edit

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strconv"
	"strings"
	"unicode/utf8"
)

// jsonString replaces one string token without reserializing numbers, object
// order or whitespace. Duplicate keys would make a pointer ambiguous.
func (r Recipe) jsonString(data []byte) ([]byte, int, error) {
	if !utf8.Valid(data) {
		return nil, 0, errors.New("invalid UTF-8")
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	start, end := -1, -1
	var walk func(string, int) error
	walk = func(pointer string, depth int) error {
		if depth > 128 {
			return errors.New("JSON nesting exceeds 128 levels")
		}
		before := int(d.InputOffset())
		token, err := d.Token()
		if err != nil {
			return err
		}
		switch token {
		case json.Delim('{'):
			seen := map[string]bool{}
			for d.More() {
				key, err := d.Token()
				if err != nil {
					return err
				}
				name, ok := key.(string)
				if !ok || seen[name] {
					return fmt.Errorf("ambiguous object key %v", key)
				}
				seen[name] = true
				name = strings.ReplaceAll(strings.ReplaceAll(name, "~", "~0"), "/", "~1")
				if err := walk(pointer+"/"+name, depth+1); err != nil {
					return err
				}
			}
			_, err = d.Token()
		case json.Delim('['):
			for i := 0; d.More(); i++ {
				if err := walk(pointer+"/"+strconv.Itoa(i), depth+1); err != nil {
					return err
				}
			}
			_, err = d.Token()
		default:
			if pointer == r.Pointer && token == r.From {
				end = int(d.InputOffset())
				offset := bytes.IndexByte(data[before:end], '"')
				if offset < 0 {
					return errors.New("expected a string")
				}
				start = before + offset
			}
		}
		return err
	}
	if err := walk("", 0); err != nil {
		return nil, 0, err
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, 0, errors.New("trailing JSON content")
	}
	if start < 0 {
		return data, 0, nil
	}
	replacement, err := json.Marshal(r.To)
	if err != nil {
		return nil, 0, err
	}
	result := make([]byte, 0, len(data)+len(replacement))
	result = append(result, data[:start]...)
	result = append(result, replacement...)
	result = append(result, data[end:]...)
	return result, 1, nil
}
