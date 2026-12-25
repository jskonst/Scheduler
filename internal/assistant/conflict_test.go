package assistant

import (
	"encoding/json"
	"strings"
	"testing"
	"time"
)

func TestConflictResolution(t *testing.T) {
	now := dialogueClock()
	m := RememberDay("1/161", now, now)
	q := Question{Kind: "lunch", Minutes: 30}
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 1)}, "1/163", q, now)
	for _, tc := range []struct {
		text, mode, evidence, option, reply string
		slots                               []string
		want                                DayQuery
	}{
		{"та же дата, пятница", "check_date", "other_date", "2. 25.12.2026", "второй вариант", []string{"date", "пятница"}, DayQuery{Group: m.Group, Question: q, Offset: 4}},
		{"среда или суббота", "ask_date", "", "1. 23.12.2026", "1", []string{"date", "среда", "date", "суббота"}, DayQuery{Group: m.Group, Question: q, Offset: 2}},
		{"та же группа 1/162", "check_group", "other_group", "1/163", "новая группа", []string{"group", "1/162"}, DayQuery{Group: "1/162", Question: q, Offset: 1}},
		{"там 1/162 или 1/166", "ask_group", "", "1/166", "1/169", []string{"group", "1/162", "group", "1/166"}, DayQuery{Group: "1/169", Question: q, Offset: 1}},
		{"столько же, сорок пять минут", "check_minutes", "other_minutes", "45 мин", "2", []string{"minutes", "сорок пять"}, DayQuery{Group: m.Group, Question: Question{Kind: "lunch", Minutes: 45}, Offset: 1}},
		{"минут я не помню сколько", "ask_minutes", "", "Сколько минут", "полчаса", nil, DayQuery{Group: m.Group, Question: q, Offset: 1}},
		{"я другое имел в виду", "ask_kind", "", "Что именно", "сколько пар", nil, DayQuery{Group: m.Group, Question: Question{Kind: "count"}, Offset: 1}},
	} {
		t.Run(tc.mode, func(t *testing.T) {
			result := analysis(phrase(tc.text, "schedule", tc.slots...))
			result.Relation, result.Conflict, result.Question, result.QuestionConfidence = "carry", tc.mode, "lunch", .99
			probe := &historyParser{analysis: result}
			req, ok := m.Parse(t.Context(), probe, tc.text, now)
			if !ok || probe.input.History.Evidence != tc.evidence {
				t.Fatal(req, probe.input.History)
			}
			day, ok := req.Resolve(now, m)
			if ok || day.Pending == "" {
				t.Fatal(day)
			}
			next, prompt := m.Clarify(day, now)
			if !strings.Contains(prompt, tc.option) || next.Group != m.Group || next.Date != m.Date || next.Question != m.Question || len(next.Trail) != len(m.Trail) {
				t.Fatal(prompt, next)
			}
			body, err := json.Marshal(next)
			var saved DayMemory
			if err != nil || json.Unmarshal(body, &saved) != nil {
				t.Fatal(err)
			}
			if _, ok := saved.FollowUp(tc.reply, now.Add(conversationTTL)); ok {
				t.Fatal("expired choice")
			}
			if _, ok := saved.FollowUp("/start", now); ok {
				t.Fatal("command taken as a choice")
			}
			repeat, ok := saved.FollowUp("не знаю", now)
			repeated, done := repeat.Resolve(now, saved)
			if !ok || done || repeated != day {
				t.Fatal(repeated)
			}
			answer, ok := saved.FollowUp(tc.reply, now)
			got, done := answer.Resolve(now, saved)
			if !ok || !done || got != tc.want {
				t.Fatal(got, tc.want)
			}
			updated := saved.Continue(Answer{Date: now.AddDate(0, 0, got.Offset)}, got.Group, got.Question, now)
			if updated.Awaiting.Field != "" || len(updated.Trail) != 2 || updated.Trail[0].Question != q {
				t.Fatal(updated)
			}
		})
	}
}

func TestConflictValidation(t *testing.T) {
	now := dialogueClock()
	m := RememberDay("ВТ-81", now.AddDate(0, 0, 1), now)
	m.Question = Question{Kind: "count"}
	text := "за тот же день во вторник"
	a := analysis(phrase(text, "schedule", "date", "во вторник"))
	a.Question, a.QuestionConfidence, a.Relation, a.Conflict = "count", .95, "carry", "check_date"
	req, ok := m.Parse(t.Context(), stubParser{a}, text, now)
	q, done := req.Resolve(now, m)
	if !ok || !done || q.Offset != 1 || q.Question != m.Question || q.Group != m.Group {
		t.Fatal(q)
	}
	if _, ok := ParseDay(t.Context(), stubParser{a}, text); ok {
		t.Fatal("no history")
	}
	for _, bad := range []string{"check_kind", "ask_group", "agree_minutes", "ask_university", "delete_date"} {
		a.Conflict = bad
		if a.valid([]rune(text)) {
			t.Fatal(bad)
		}
	}
	a.Conflict = "check_date"
	a.Actions[0].Intent = "change_group"
	if a.valid([]rune(text)) {
		t.Fatal("write action accepted")
	}
}

func TestConflictAbsoluteDays(t *testing.T) {
	now := time.Date(2026, 12, 31, 23, 59, 0, 0, time.FixedZone("MSK", 3*3600))
	m := RememberDay("1/331", now, now)
	r := DayRequest{contextual: true, conflict: "ask_date", values: [2]string{"сегодня", "завтра"}}
	q, ok := r.Resolve(now, m)
	next, prompt := m.Clarify(q, now)
	if ok || !strings.Contains(prompt, "01.01.2027") {
		t.Fatal(prompt)
	}
	later := now.Add(2 * time.Minute)
	pick, ok := next.FollowUp("2", later)
	out, resolved := pick.Resolve(later, next)
	if !ok || !resolved || out.Offset != 0 {
		t.Fatal(out)
	}
}
