package agent

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"time"
	"unicode/utf8"
)

// streamResponse accepts Chat Completions' one-data-line-per-event SSE dialect.
// A truncated stream may contain syntactically valid edits. Require both the
// stop reason and the end marker before handing any changes to the verifier.
func streamResponse(body io.Reader, display func(string)) (response, error) {
	var result response
	sc := bufio.NewScanner(io.LimitReader(body, 8<<20))
	sc.Buffer(make([]byte, 8<<10), 1<<20)
	var content strings.Builder
	stopped := false
	for sc.Scan() {
		received := time.Now()
		line := sc.Bytes()
		if len(line) == 0 || line[0] == ':' {
			continue
		}
		data, ok := bytes.CutPrefix(line, []byte("data:"))
		if !ok {
			return result, errors.New("expected a Chat Completions event stream")
		}
		data = bytes.TrimSpace(data)
		if bytes.Equal(data, []byte("[DONE]")) {
			if !stopped {
				return result, errors.New("provider ended before a stop event")
			}
			result.Choices = []choice{{Finish: "stop", Message: message{Content: content.String()}}}
			return result, nil
		}
		var event response
		if !utf8.Valid(data) || json.Unmarshal(data, &event) != nil || len(event.Choices) > 1 || event.Error != nil {
			return result, errors.New("invalid model event")
		}
		if event.Usage != nil {
			result.Usage = event.Usage
		}
		if len(event.Choices) == 0 {
			continue
		}
		c := event.Choices[0]
		if stopped || c.Index != 0 || c.Finish != "" && c.Finish != "stop" {
			return result, errors.New("unexpected model finish or extra choice")
		}
		if part := c.Delta.Content; part != "" {
			if len(part) > 1<<20-content.Len() {
				return result, errors.New("streamed edits exceed 1 MiB")
			}
			display(part)
			if content.Len() == 0 {
				us := time.Since(received).Microseconds()
				result.DisplayUS = &us
			}
			content.WriteString(part)
		}
		stopped = c.Finish == "stop"
	}
	if err := sc.Err(); err != nil {
		return result, err
	}
	return result, errors.New("incomplete or oversized model event stream")
}
