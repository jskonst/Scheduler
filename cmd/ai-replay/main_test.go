package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func TestFeedbackAndDialogueIsolation(t *testing.T) {
	var input, output bytes.Buffer
	enc := json.NewEncoder(&input)
	first, follow := "покажи все пары на завтра", "а сколько всего пар тогда"
	for _, chain := range [][]string{{first, follow}, {first}} {
		if err := enc.Encode(chain); err != nil {
			t.Fatal(err)
		}
		for i, text := range chain {
			slots := []map[string]any{}
			question := "count"
			if i == 0 {
				question = "day"
				slots = append(slots, map[string]any{"name": "date", "start": len([]rune(text)) - 6, "end": len([]rune(text))})
			}
			result := map[string]any{
				"schema": 1, "version": strings.Repeat("a", 64), "confidence": .99, "question": question, "question_confidence": .99,
				"actions": []any{map[string]any{"intent": "schedule", "start": 0, "end": len([]rune(text)), "slots": slots}},
			}
			if i > 0 {
				result["relation"] = "follow"
			}
			if err := enc.Encode(result); err != nil {
				t.Fatal(err)
			}
		}
	}
	b := bridge{in: json.NewDecoder(&input), out: json.NewEncoder(&output)}
	if err := b.run(); err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(&output)
	for i := range 3 {
		var req struct{ History *struct{ Last string } }
		var got outcome
		if err := dec.Decode(&req); err != nil {
			t.Fatal(err)
		}
		if (req.History != nil) != (i == 1) || req.History != nil && req.History.Last != "day" {
			t.Fatal(i, req)
		}
		if err := dec.Decode(&got); err != nil {
			t.Fatal(err)
		}
		if !got.Resolved || got.Query.Offset != 1 {
			t.Fatal(i, got)
		}
	}
}
