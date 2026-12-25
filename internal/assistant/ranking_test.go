package assistant

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestRankedReferences(t *testing.T) {
	now := time.Date(2026, 12, 21, 10, 5, 0, 0, time.UTC)
	m := Answer{Date: now}.Memory("5/671", Question{Kind: "count", Subject: "физика"}, now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 1)}, "5/617", Question{Kind: "count", Subject: "алгебра"}, now)
	m = m.Continue(Answer{Date: now}, "5/617", Question{Kind: "last", Subject: "алгебра"}, now)
	h := m.history(now)
	payload, err := json.Marshal(h)
	if err != nil || strings.Contains(string(payload), "617") || strings.Contains(string(payload), "алгебра") ||
		!reflect.DeepEqual(h.Changes, []int{0, dateChanged, groupChanged | subjectChanged}) {
		t.Fatal(string(payload), err)
	}
	text := "повтори самый первый подсчёт"
	a := analysis(phrase(text, "schedule"))
	a.Question, a.QuestionConfidence, a.Relation = "count", .99, "carry"
	a.Tracking = &Tracking{"keep", "keep", "keep"}
	for _, ref := range []int{1, 2, 3, 4, historyLimit + 1} {
		a.Reference = ref
		req, parsed := m.Parse(t.Context(), stubParser{a}, text, now)
		q, ok := req.Resolve(now, m)
		if (parsed && ok) != (ref == 2 || ref == 3) {
			t.Fatalf("reference %d accepted=%v", ref, parsed && ok)
		}
		if ref == 3 && (q.Group != "5/671" || q.Question.Subject != "физика" || q.Offset != 0 || q.Question.Kind != "count") {
			t.Fatal(q)
		}
		if ref == 2 && (q.Group != "5/617" || q.Question.Subject != "алгебра" || q.Offset != 1) {
			t.Fatal(q)
		}
		if _, ok := req.Resolve(now.Add(conversationTTL), m); ok {
			t.Fatal("expired ranked context")
		}
	}
	a.Reference = 3
	a.Question = "first"
	req, _ := m.Parse(t.Context(), stubParser{a}, text, now)
	if q, ok := req.Resolve(now, m); ok || q.Pending != "history" {
		t.Fatal(q)
	}
	a.Tracking = &Tracking{"keep", "keep", "back"}
	a.Question = "last"
	req, _ = m.Parse(t.Context(), stubParser{a}, text, now)
	q, ok := req.Resolve(now, m)
	if !ok || q.Group != "5/617" || q.Question.Subject != "физика" || q.Question.Kind != "last" {
		t.Fatal(q)
	}
	a.Reference = 2
	req, _ = m.Parse(t.Context(), stubParser{a}, text, now)
	if q, ok := req.Resolve(now, m); ok || q.Pending != "history" {
		t.Fatal(q)
	}
}

func TestRankedRecallRestoresDuration(t *testing.T) {
	now := time.Now()
	m := Answer{Date: now}.Memory("ПМ-51", Question{Kind: "gaps", Minutes: 39}, now)
	m = m.Continue(Answer{Date: now}, "ПМ-15", Question{Kind: "last"}, now)
	text := "вспомни те перерывы"
	a := analysis(phrase(text, "schedule"))
	a.Question, a.QuestionConfidence, a.Relation, a.Reference = "gaps", .99, "carry", 2
	a.Tracking = &Tracking{"keep", "keep", "reset"}
	r, ok := m.Parse(t.Context(), stubParser{a}, text, now)
	q, resolved := r.Resolve(now, m)
	if !ok || !resolved || q.Group != "ПМ-51" || q.Question.Minutes != 39 {
		t.Fatal(q)
	}
}
