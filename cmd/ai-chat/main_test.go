package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
	"time"
)

func TestConsole(t *testing.T) {
	version := strings.Repeat("a", 64)
	var requests, answers, out bytes.Buffer
	encoder := json.NewEncoder(&answers)
	for _, payload := range []string{
		`{"schema":1,"confidence":0.97,"question":"count","question_confidence":0.97,"actions":[{"intent":"schedule","start":0,"end":17,"slots":[]}]}`,
		`{"schema":1,"confidence":0.97,"reliability":0.12,"question":"count","question_confidence":0.99,"relation":"carry","conflict":"ask_group","actions":[{"intent":"schedule","start":0,"end":13,"slots":[]}]}`,
	} {
		var data map[string]any
		if err := json.Unmarshal([]byte(payload), &data); err != nil {
			t.Fatal(err)
		}
		data["version"] = version
		if err := encoder.Encode(data); err != nil {
			t.Fatal(err)
		}
	}
	c := &console{version: version, send: json.NewEncoder(&requests), receive: json.NewDecoder(&answers)}
	input := strings.NewReader("\uFEFFпривет\n/debug\nсколько пар у нас\nдругая группа\n4/149\n/reset\nзавтра\n/exit\n")
	if err := chatAt(c, input, &out, false, time.Date(2026, 12, 21, 10, 5, 0, 0, time.FixedZone("MSK", 3*3600))); err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"Привет! Сегодня 21.12.2026", "Для какой группы", "12.0%", "4/149 · 21.12.2026", "Всего пар", "Контекст сброшен", "4/147 · 22.12.2026"} {
		if !strings.Contains(out.String(), want) {
			t.Fatalf("missing %q in %s", want, out.String())
		}
	}
	if strings.Count(requests.String(), "\n") != 2 {
		t.Fatal(requests.String())
	}
}
