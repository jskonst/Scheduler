package assistant

import (
	"encoding/json"
	"testing"
	"time"
)

func TestCorrectionKeepsTargetUnlessOwnGroupRequested(t *testing.T) {
	now := time.Now()
	m := Answer{Date: now.AddDate(0, 0, 2)}.Memory("4/117", Question{Kind: "count"}, now)
	for text, group := range map[string]string{
		"первую пару меня интересует когда":   "4/117",
		"ты меня не понял, я про первую пару": "4/117",
		"нас интересует первая пара у них":    "4/117",
		"первая пара для меня":                "",
		"а у нас первая когда":                "",
	} {
		a := analysis(phrase(text, "schedule"))
		a.Question, a.QuestionConfidence, a.Relation = "first", .97, "follow"
		r, ok := m.Parse(t.Context(), stubParser{a}, text, now)
		q, valid := r.Resolve(now, m)
		if !ok || !valid || q.Group != group || q.Question.Kind != "first" || q.Offset != 2 {
			t.Errorf("%s => %+v", text, q)
		}
	}
}

func TestLiveGroupAndPartialDuration(t *testing.T) {
	now := time.Now()
	m := RememberDay("4/117", now, now)
	for input, group := range map[string]string{"а у нас сейчас?": "", "у нашей группы сейчас": "", "у них сейчас?": "4/117"} {
		r, ok := m.FollowUp(input, now)
		q, valid := r.Resolve(now, m)
		if !ok || !valid || q.Group != group || q.Question.Kind != "current" || q.Offset != 0 {
			t.Fatal(q, ok, valid)
		}
	}
	m.Question = Question{Kind: "gaps"}
	for _, fragment := range []string{"тридцать", "две", "тридцать две"} {
		text := "если мне надо тридцать две минуты"
		a := analysis(phrase(text, "schedule", "minutes", fragment))
		a.Question, a.QuestionConfidence, a.Relation = "gaps", .99, "carry"
		r, ok := m.Parse(t.Context(), stubParser{a}, text, now)
		q, valid := r.Resolve(now, m)
		if !ok || !valid || q.Question.Minutes != 32 {
			t.Fatal(fragment, q, ok, valid)
		}
	}
}

func TestRecallChoosesMostRecentCorrection(t *testing.T) {
	now := time.Date(2026, 12, 21, 21, 0, 0, 0, time.UTC)
	m := RememberDay("3/801", now, now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 1)}, "3/801", Question{Kind: "lunch", Minutes: 30}, now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 2)}, "3/817", Question{Kind: "lunch", Minutes: 23}, now)
	for i := 0; i < 12; i++ {
		m = m.Continue(Answer{Date: now}, "", Question{Kind: "count"}, now)
	}
	payload, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	var restored DayMemory
	if err := json.Unmarshal(payload, &restored); err != nil {
		t.Fatal(err)
	}
	text := "верни прежний вопрос об обеде"
	a := analysis(phrase(text, "schedule"))
	a.Question, a.QuestionConfidence, a.Relation = "lunch", .99, "recall"
	for _, ref := range []int{0, 1, 13, 14, 15, 16, -1} {
		a.Reference = ref
		r, ok := restored.Parse(t.Context(), stubParser{a}, text, now)
		q, valid := r.Resolve(now, restored)
		if (ok && valid) != (ref == 13) {
			t.Fatalf("reference %d accepted=%v", ref, ok && valid)
		}
		if ok && valid {
			if q.Group != "3/817" || q.Offset != 2 || q.Question.Minutes != 23 || q.Question.Kind != "lunch" {
				t.Fatal(q)
			}
			if _, ok := r.Resolve(now.Add(conversationTTL), restored); ok {
				t.Fatal("expired reference accepted")
			}
		}
	}
	m = m.Continue(Answer{Date: now}, "", Question{Kind: "next"}, now)
	if len(m.Trail) != historyLimit-1 || m.Trail[len(m.Trail)-1].Question.Minutes != 30 {
		t.Fatal(m.Trail)
	}
	if len(m.Continue(Answer{Date: now}, "", Question{}, now.Add(conversationTTL)).Trail) != 0 {
		t.Fatal("expired trail retained")
	}
}

func TestRepairValidatesReplacedSlot(t *testing.T) {
	now := time.Date(2026, 12, 21, 11, 0, 0, 0, time.UTC)
	m := Answer{Date: now.AddDate(0, 0, 2)}.Memory("4/412", Question{Kind: "lunch", Minutes: 32}, now)
	for _, tc := range []struct {
		text            string
		slots           []string
		group           string
		offset, minutes int
	}{
		{"не в среду, а в четверг", []string{"scope", "в среду", "date", "в четверг"}, "4/412", 3, 32},
		{"давай 4/431 вместо 4/412", []string{"group", "4/431", "scope", "4/412"}, "4/431", 2, 32},
		{"не 32, а 41 минута", []string{"scope", "32", "minutes", "41 минута"}, "4/412", 2, 41},
		{"вместо 15 давай 41 минуту", []string{"scope", "15", "minutes", "41 минуту"}, "", 0, 0},
		{"не во вторник а завтра", []string{"scope", "во вторник", "date", "завтра"}, "", 0, 0},
		{"не 4/777, а 4/123", []string{"scope", "4/777", "group", "4/123"}, "", 0, 0},
		{"не 32, а на завтра", []string{"scope", "32", "date", "на завтра"}, "", 0, 0},
		{"не 32, а 41 или 65", []string{"scope", "32", "minutes", "41"}, "", 0, 0},
	} {
		a := analysis(phrase(tc.text, "schedule", tc.slots...))
		a.Question, a.QuestionConfidence, a.Relation = "lunch", .99, "repair"
		r, ok := m.Parse(t.Context(), stubParser{a}, tc.text, now)
		q, resolved := r.Resolve(now, m)
		if (ok && resolved) != (tc.group != "") || ok && resolved && (q.Group != tc.group || q.Offset != tc.offset || q.Question.Minutes != tc.minutes) {
			t.Errorf("%s => %+v %v %v", tc.text, q, ok, resolved)
		}
	}
}

func TestClarificationKeepsHistoryWithoutRenewingUnknownInput(t *testing.T) {
	now := time.Now()
	m := Answer{Date: now}.Memory("2/811", Question{Kind: "count"}, now)
	retry, _ := m.Clarify(DayQuery{}, now.Add(time.Minute))
	if !retry.At.Equal(now) || retry.Question != m.Question {
		t.Fatal(retry)
	}
	pending, _ := retry.Clarify(DayQuery{Pending: "date", Question: Question{Kind: "last"}}, now.Add(time.Minute))
	if len(pending.Trail) != 1 || pending.Trail[0].Question != m.Question {
		t.Fatal(pending)
	}
	stale, _ := retry.Clarify(DayQuery{}, now.Add(conversationTTL))
	if !stale.At.IsZero() {
		t.Fatal(stale)
	}
}
