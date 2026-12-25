package assistant

import (
	"context"
	"encoding/json"
	"reflect"
	"strings"
	"testing"
	"time"
)

type historyParser struct {
	analysis Analysis
	input    Request
}

func (p *historyParser) Parse(_ context.Context, input Request) (Analysis, error) {
	p.input = input
	return p.analysis, nil
}

func TestNeuralCarryAndExpiry(t *testing.T) {
	now := time.Date(2026, 12, 21, 9, 0, 0, 0, time.UTC)
	text := "следом проверь на среду"
	m := RememberDay("9/810", now, now)
	next := m.Continue(Answer{Date: now.AddDate(0, 0, 1)}, "9/810", Question{Kind: "lunch", Minutes: 27}, now)
	a := analysis(phrase(text, "schedule", "date", "на среду"))
	a.Question, a.QuestionConfidence, a.Relation = "lunch", .99, "carry"
	probe := &historyParser{analysis: a}
	r, ok := next.Parse(t.Context(), probe, text, now)
	if !ok || !reflect.DeepEqual(probe.input.History, &History{Previous: "day", Last: "lunch", Duration: true, Topics: []string{"lunch", "day"}, Evidence: "other_date", GroupActive: true, OtherDay: true, Changes: []int{0, dateChanged}}) {
		t.Fatal(probe.input)
	}
	payload, err := json.Marshal(probe.input.History)
	if err != nil || strings.Contains(string(payload), "810") || strings.Contains(string(payload), "27") {
		t.Fatal(string(payload), err)
	}
	q, ok := r.Resolve(now, next)
	if !ok || q.Question != next.Question || q.Group != "9/810" || q.Offset != 2 {
		t.Fatal(q)
	}
	if _, valid := r.Resolve(now.Add(conversationTTL), next); valid {
		t.Fatal("accepted after expiration")
	}
	r, _ = next.Parse(t.Context(), probe, text, now.Add(conversationTTL))
	if _, valid := r.Resolve(now.Add(conversationTTL), next); valid || probe.input.History != nil {
		t.Fatal("used expired context")
	}
}

func TestDurationAndDateInflections(t *testing.T) {
	now := time.Date(2026, 12, 21, 10, 0, 0, 0, time.UTC)
	for phrase, want := range map[string]int{"двадцати трёх минут": 23, "сорока двух": 42, "десяти": 10} {
		if got, ok := durationMinutes(phrase); !ok || got != want {
			t.Errorf("%s => %v, %v", phrase, got, ok)
		}
	}
	if offset, ok := dateOffset("для четверга", now); !ok || offset != 3 {
		t.Fatal(offset, ok)
	}
}

func TestDialogueRelations(t *testing.T) {
	now := time.Date(2026, 12, 21, 9, 0, 0, 0, time.UTC)
	m := Answer{LessonAt: "08:30", Date: now.AddDate(0, 0, 2)}.Memory("4/555", Question{Kind: "first"}, now)
	for _, tc := range []struct {
		mode, question, group string
		offset                int
		lesson                string
		ok                    bool
	}{
		{"follow", "count", "4/555", 2, "", true},
		{"new", "count", "", 0, "", true},
		{"own", "first", "", 2, "", true},
		{"detail", "first", "4/555", 2, "08:30", true},
		{"carry", "count", "", 0, "", false},
		{"detail", "last", "", 0, "", false},
		{"edit", "last", "", 0, "", false},
	} {
		text := "ещё вопрос"
		a := analysis(phrase(text, "schedule"))
		a.Question, a.QuestionConfidence, a.Relation = tc.question, .98, tc.mode
		r, ok := m.Parse(t.Context(), stubParser{a}, text, now)
		q, valid := r.Resolve(now, m)
		if (ok && valid) != tc.ok || tc.ok && (q.Group != tc.group || q.Offset != tc.offset || q.Question.Kind != tc.question || q.Question.LessonAt != tc.lesson) {
			t.Errorf("%+v => %+v %v %v", tc, q, ok, valid)
		}
	}
}
