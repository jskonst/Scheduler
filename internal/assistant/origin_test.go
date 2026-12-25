package assistant

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func TestRepairAtOriginRewritesOnlyInheritingFrames(t *testing.T) {
	now := dialogueClock()
	old := RememberDay("1/441", now, now).Observe("У 1/441 что сегодня?", now)
	m := old.Continue(Answer{Date: now.AddDate(0, 0, 1)}, "1/414", Question{Kind: "count"}, now).Observe("Сколько пар завтра у 1/415", now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 3)}, m.Group, Question{Kind: "first"}, now).Observe("когда первая в четверг", now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 4)}, m.Group, Question{Kind: "last", Subject: "физике"}, now).Observe("когда последняя в пятницу по физике", now)
	data, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	var saved DayMemory
	if err = json.Unmarshal(data, &saved); err != nil {
		t.Fatal(err)
	}
	history, err := json.Marshal(saved.history(now))
	if err != nil || strings.Contains(string(history), "415") || strings.Contains(string(history), "физик") || strings.Contains(string(data), "Сколько пар") {
		t.Fatal(string(history), err)
	}
	text := "выше ты неправильно понял группу"
	a := analysis(phrase(text, "schedule"))
	a.Origin = &Origin{Field: "group", Step: 3, Source: "hint"}
	req, ok := saved.Parse(t.Context(), stubParser{a}, text, now)
	query, good := req.Resolve(now, saved)
	if !ok || !good || query.Group != "1/415" || query.Offset != 4 || query.Question != saved.Question {
		t.Fatal(query)
	}
	next := saved.Repaired(query, now)
	if saved.Group != "1/414" || saved.Trail[0].Group != "1/414" {
		t.Fatal("mutated input")
	}
	for i := range 3 {
		if next.frame(i).Group != "1/415" || next.frame(i).Date != saved.frame(i).Date || next.frame(i).Question != saved.frame(i).Question {
			t.Fatal(i, next.frame(i))
		}
	}
	if !reflect.DeepEqual(next.frame(3), saved.frame(3)) {
		t.Fatal("rewrote unrelated history")
	}
	if next.historicalValue("group", false) != "1/441" {
		t.Fatal("corrupt value returned")
	}
	if _, ok = req.Resolve(now.Add(conversationTTL), m); ok {
		t.Fatal("expired repair")
	}
	if _, ok = req.Resolve(now, next); ok {
		t.Fatal("repeated repair")
	}
}

func TestSubjectHintDoesNotShortenExplicitDiscipline(t *testing.T) {
	now := dialogueClock()
	for _, name := range []string{"химии полимеров", "истории мировой культуры", "английскому языку для инженеров"} {
		m := RememberDay("3/119", now, now)
		m.Question.Subject = name
		m = m.Observe("какие пары по "+name+" на среду?", now)
		path := m.originPath()
		if m.Clues.Subject != name || len(path) != 1 || path[0]&(originBits["subject"]<<8) != 0 {
			t.Fatalf("shortened %q to %q", name, m.Clues.Subject)
		}
	}
	m := RememberDay("3/119", now, now)
	m.Question.Subject = "истории государства"
	m = m.Observe("сколько пар по истории завтра?", now)
	if m.Clues.Subject != "истории" || m.originPath()[0]&(originBits["subject"]<<8) == 0 {
		t.Fatal("unconfirmed suffix hid an actual subject conflict")
	}
}

func TestOriginBoundaries(t *testing.T) {
	now := dialogueClock()
	m := RememberDay("4/201", now, now).Observe("Пары у 4/201 завтра", now)
	origin := Origin{Field: "date", Step: 2, Source: "hint"}
	for _, explicit := range []string{"а сегодня у них сколько пар", "покажи занятия на сегодня"} {
		next := m.Continue(Answer{Date: now}, m.Group, Question{Kind: "count"}, now).Observe(explicit, now)
		if _, ok := (DayRequest{origin: &origin}).Resolve(now, next); ok {
			t.Fatal("crossed a confirmation")
		}
	}
	text := "ты перепутал группу"
	for _, o := range []Origin{{"date", 0, "hint"}, {"date", 16, "before"}, {"role", 2, "hint"}, {"group", 1, "explicit"}, {"topic", 1, "invalid"}} {
		a := analysis(phrase(text, "schedule"))
		a.Origin = &o
		if a.valid([]rune(text)) {
			t.Fatal(o)
		}
	}
	for _, intent := range []string{"register", "daily_on", "lesson_room", "change_group", "note"} {
		a := analysis(phrase(text, intent))
		a.Origin = &origin
		if a.valid([]rune(text)) {
			t.Fatal(intent)
		}
	}
}
