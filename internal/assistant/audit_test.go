package assistant

import (
	"fmt"
	"strconv"
	"strings"
	"testing"
	"time"
)

func auditCase(t *testing.T, tag string, want DayQuery, now time.Time) (DayMemory, DayQuery) {
	t.Helper()
	parts := strings.Split(tag, ".")
	mode, field := parts[0], parts[1]
	delay, err := strconv.Atoi(parts[2])
	if err != nil || delay < 1 || delay > historyLimit-2 {
		t.Fatal(tag)
	}
	start := Answer{Date: now.AddDate(0, 0, 4)}
	current := Question{Kind: "count"}
	group := want.Group
	clue, confirm := "", ""
	switch field {
	case "subject":
		current.Subject = want.Question.Subject
		clue = "Сколько пар по " + current.Subject + " в пятницу?"
		confirm = "и по физике тоже"
		if mode != "clean" {
			current.Subject = "физике"
		}
		if mode == "barrier" {
			want.Question.Subject = current.Subject
		}
	case "group":
		clue = "А сколько занятий у " + group + " в пятницу?"
		confirm = "теперь группа 6/902"
		if mode != "clean" {
			group = "6/902"
		}
		if mode == "barrier" {
			want.Group = group
		}
	case "date":
		clue, confirm = "что у них в пятницу по парам", "на среду давай"
		if mode != "clean" {
			start.Date = now.AddDate(0, 0, 2)
		}
		if mode == "barrier" {
			want.Offset = 2
		}
	default:
		t.Fatal(tag)
	}
	m := RememberDay("3/119", now, now).Continue(start, group, current, now).Observe(clue, now)
	for j := 0; j < delay; j++ {
		if field != "subject" {
			current.Kind = []string{"first", "last", "count"}[j%3]
		}
		if field != "group" {
			group = fmt.Sprintf("3/%d", 327+j)
			if j == delay-1 {
				group = want.Group
			}
		}
		m = m.Continue(start, group, current, now)
		if mode == "barrier" && j == delay/2 {
			m = m.Observe(confirm, now)
		}
	}
	return m, want
}

func TestAuditOnlyReplacesInheritedField(t *testing.T) {
	now := dialogueClock()
	want := DayQuery{Group: "2/736", Offset: 4, Question: Question{Kind: "last"}}
	m, _ := auditCase(t, "fault.date.5", want, now)
	r := DayRequest{tracking: &Tracking{"set", "keep", "reset"}, question: want.Question, group: "1/398", audit: &Origin{"date", 6, "hint"}}
	got, ok := r.Resolve(now, m)
	if !ok || got.Group != "1/398" || got.Offset != 4 || got.Question != want.Question {
		t.Fatal(got)
	}
	next := m.Repaired(got, now)
	if next.Date == m.Date || next.Group != m.Group || next.Trail[4].Date != next.Date || next.Trail[5].Date != m.Trail[5].Date {
		t.Fatal(next)
	}
	for _, mode := range []string{"clean", "barrier"} {
		safe, _ := auditCase(t, mode+".date.5", want, now)
		if _, ok := r.Resolve(now, safe); ok {
			t.Fatal(mode)
		}
	}
	if _, ok := r.Resolve(now.Add(conversationTTL), m); ok {
		t.Fatal("expired")
	}
	r.tracking.Date = "set"
	if _, ok := r.Resolve(now, m); ok {
		t.Fatal("explicit date overwritten")
	}
}

func TestAuditProtocol(t *testing.T) {
	text := "какие у них пары"
	a := analysis(phrase(text, "schedule"))
	a.Question, a.QuestionConfidence, a.Relation = "day", .99, "follow"
	a.Tracking = &Tracking{"keep", "keep", "reset"}
	a.Audit = &Origin{"group", 5, "hint"}
	if !a.valid([]rune(text)) {
		t.Fatal(a)
	}
	for _, o := range []Origin{{"date", 0, "hint"}, {"group", 16, "hint"}, {"group", 3, "explicit"}, {"topic", 1, "hint"}, {"subject", 1, "hint"}} {
		a.Audit = &o
		if a.valid([]rune(text)) {
			t.Fatal(o)
		}
	}
	a.Audit = &Origin{"group", 5, "hint"}
	a.Actions[0].Intent = "change_group"
	if a.valid([]rune(text)) {
		t.Fatal("write")
	}
}
