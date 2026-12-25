package assistant

import (
	"testing"
	"time"
)

func TestIndependentTracking(t *testing.T) {
	now := time.Date(2026, 12, 21, 12, 0, 0, 0, time.UTC)
	m := RememberDay("3/701", now, now)
	m.Question = Question{Kind: "count", Subject: "история"}
	steps := []struct {
		req  DayRequest
		want DayQuery
	}{
		{DayRequest{tracking: &Tracking{"set", "keep", "keep"}, group: "3/702", ellipsis: true},
			DayQuery{Group: "3/702", Question: Question{Kind: "count", Subject: "история"}}},
		{DayRequest{tracking: &Tracking{"keep", "set", "set"}, date: "завтра", question: Question{Kind: "last", Subject: "алгебра"}},
			DayQuery{Group: "3/702", Offset: 1, Question: Question{Kind: "last", Subject: "алгебра"}}},
		{DayRequest{tracking: &Tracking{"back", "keep", "keep"}, ellipsis: true},
			DayQuery{Group: "3/701", Offset: 1, Question: Question{Kind: "last", Subject: "алгебра"}}},
		{DayRequest{tracking: &Tracking{"keep", "keep", "back"}, question: Question{Kind: "first"}},
			DayQuery{Group: "3/701", Offset: 1, Question: Question{Kind: "first", Subject: "история"}}},
		{DayRequest{tracking: &Tracking{"keep", "back", "keep"}, ellipsis: true},
			DayQuery{Group: "3/701", Question: Question{Kind: "first", Subject: "история"}}},
		{DayRequest{tracking: &Tracking{"keep", "keep", "reset"}},
			DayQuery{Group: "3/701"}},
	}
	for i, step := range steps {
		q, ok := step.req.Resolve(now, m)
		if !ok || q != step.want {
			t.Fatalf("step %d: %+v", i, q)
		}
		m = m.Continue(Answer{Date: now.AddDate(0, 0, q.Offset)}, q.Group, q.Question, now)
	}
	if _, ok := steps[0].req.Resolve(now.Add(conversationTTL), m); ok {
		t.Fatal("kept an expired group")
	}
	q, ok := steps[2].req.Resolve(now, RememberDay("3/701", now, now))
	if ok || q.Pending != "history" {
		t.Fatal(q)
	}
}

func TestExplicitOwnOverridesTracking(t *testing.T) {
	now := time.Now()
	text := "сколько моих занятий в четверг"
	a := analysis(phrase(text, "schedule", "date", "в четверг"))
	a.Question, a.QuestionConfidence, a.Relation = "count", .99, "follow"
	a.Tracking = &Tracking{"keep", "set", "reset"}
	m := RememberDay("3/704", now, now)
	r, ok := m.Parse(t.Context(), &historyParser{analysis: a}, text, now)
	if !ok {
		t.Fatal(r)
	}
	if q, valid := r.Resolve(now, m); !valid || q.Group != "" || q.Question.Kind != "count" || a.Tracking.Group != "keep" {
		t.Fatal(q)
	}
	for _, bad := range []Tracking{{"set", "set", "reset"}, {"back", "keep", "reset"}, {"keep", "set", "invalid"}} {
		a.Tracking = &bad
		if a.valid([]rune(text)) {
			t.Fatal(bad)
		}
	}
	a.Relation = ""
	a.Tracking = &Tracking{"keep", "set", "reset"}
	if a.valid([]rune(text)) {
		t.Fatal("history needed")
	}
}
