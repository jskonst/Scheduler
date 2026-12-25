package assistant

import (
	"testing"
	"time"
)

func TestExplicitSubjectReference(t *testing.T) {
	now := time.Now()
	m := RememberDay("4/147", now, now)
	m.Question = Question{Subject: "Теория вероятностей", Catalog: true}
	text := "А во сколько первая по этому предмету?"
	q := m.SubjectHint(Question{Kind: "first"}, text, now)
	if q.Subject != m.Question.Subject || q.Kind != "first" || !q.Catalog {
		t.Fatal(q)
	}
	for _, item := range []string{"не по этому предмету", "теперь все занятия без фильтра"} {
		if q := m.SubjectHint(Question{}, item, now); q.Catalog {
			t.Fatal(q)
		}
	}
	if q := m.SubjectHint(Question{}, text, now.Add(conversationTTL)); q.Subject != "" {
		t.Fatal(q)
	}
	m.AwaitSubject = true
	if q := m.SubjectHint(Question{}, text, now); q.Subject != "" {
		t.Fatal(q)
	}
}

func TestScopedAliases(t *testing.T) {
	entries := []dictionaryEntry{
		{"граф", "Графика", "subject", ""},
		{"граф", "Инженерная графика", "subject", "ivgpu"},
		{"граф", "Компьютерная графика", "subject", "ispu"},
		{"граф сетей", "Теория графов", "subject", ""},
		{"политех", "ivgpu", "university", ""},
	}
	for _, tc := range []struct{ school, text, want string }{
		{"ivgpu", "Пары по ГРАФ?", "Инженерная графика"},
		{"ispu", "по граф", "Компьютерная графика"},
		{"other", "по граф", "Графика"},
		{"ivgpu", "граф сетей", "Теория графов"},
		{"ivgpu", "график", ""},
		{"ispu", "политех", ""},
	} {
		if got := dictionaryMatch(entries, tc.text, "subject", tc.school); got != tc.want {
			t.Fatal(tc, got)
		}
	}
}
