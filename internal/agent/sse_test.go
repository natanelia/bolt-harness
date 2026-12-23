package agent

import (
	"fmt"
	"strings"
	"testing"
)

func TestEventStream(t *testing.T) {
	stream := `: ping

data: {"choices":[{"index":0,"delta":{"role":"assistant"}}]}

data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}

data: {"choices":[{"index":0,"delta":{"content":" world"},"finish_reason":"stop"}]}

data: {"choices":[],"usage":{"completion_tokens":4,"prompt_tokens":20}}

data: [DONE]

`
	var displayed strings.Builder
	answer, err := streamResponse(strings.NewReader(stream), func(part string) { displayed.WriteString(part) })
	if err != nil || answer.DisplayUS == nil || answer.Usage == nil || answer.Usage.Completion != 4 || answer.Choices[0].Message.Content != "hello world" || displayed.String() != "hello world" {
		t.Fatal(answer, err)
	}
	for _, bad := range []string{
		strings.Replace(stream, "[DONE]", "", 1),
		strings.Replace(stream, "stop", "length", 1),
		strings.Replace(stream, "stop", "", 1),
		strings.Replace(stream, `"index":0`, `"index":1`, 1),
		`data: {"error":{"message":"failure"}}`,
	} {
		if _, err := streamResponse(strings.NewReader(bad), func(string) {}); err == nil {
			t.Error("accepted incomplete stream")
		}
	}
}

func BenchmarkFirstChunk(b *testing.B) {
	for i := 0; i < b.N; i++ {
		response, err := streamResponse(strings.NewReader("data: {\"choices\":[{\"delta\":{\"content\":\"a\"},\"finish_reason\":\"stop\"}]}\n\ndata: [DONE]\n"), func(part string) {
			if part != "a" {
				b.Fatal(fmt.Sprint(part))
			}
		})
		if err != nil || response.DisplayUS == nil {
			b.Fatal(err)
		}
	}
}
