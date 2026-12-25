package assistant

import (
	"reflect"
	"strings"
	"testing"
)

func TestReviewAsksAboutSubjectWithoutLosingFilter(t *testing.T) {
	now := dialogueClock()
	m := RememberDay("3/104", now.AddDate(0, 0, 1), now)
	m.Question = Question{Kind: "count", Subject: "математике"}
	for _, text := range []string{"по экономике или по физике, не уверен", "не знаю, снимать фильтр или нет"} {
		a := analysis(phrase(text, "schedule"))
		a.Review = "clarify"
		req, ok := m.Parse(t.Context(), &historyParser{analysis: a}, text, now)
		if !ok {
			t.Fatal(text)
		}
		query, resolved := req.Resolve(now, m)
		next, prompt := m.Clarify(query, now)
		if resolved || !strings.Contains(prompt, "Какой предмет") || !reflect.DeepEqual(next, m) {
			t.Fatal(text, query, next, prompt)
		}
	}
}

func TestReviewKeepsLastConfirmedMemory(t *testing.T) {
	now := dialogueClock()
	m := RememberDay("3/104", now, now)
	m.Question.Kind = "count"
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 2)}, "3/140", Question{Kind: "first"}, now)
	text := "верни дату или группу"
	a := analysis(phrase(text, "schedule"))
	a.Review = "clarify"
	req, ok := m.Parse(t.Context(), &historyParser{analysis: a}, text, now)
	if !ok {
		t.Fatal("review prompt not parsed")
	}
	query, ok := req.Resolve(now, m)
	if ok || query.Pending != "review" {
		t.Fatal(query)
	}
	next, prompt := m.Clarify(query, now)
	if prompt != reviewPrompt || !reflect.DeepEqual(next, m) {
		t.Fatalf("memory changed: %+v", next)
	}
	text = "верни только группу"
	a = analysis(phrase(text, "schedule"))
	a.Review, a.Question, a.QuestionConfidence, a.Relation = "revise", "first", .97, "carry"
	a.Tracking = &Tracking{"back", "keep", "keep"}
	req, ok = next.Parse(t.Context(), &historyParser{analysis: a}, text, now)
	if !ok {
		t.Fatal("revised request not parsed")
	}
	query, ok = req.Resolve(now, next)
	if !ok || query.Group != "3/104" || query.Offset != 2 || query.Question.Kind != "first" {
		t.Fatal(query)
	}
}

func TestReviewOnlyAppliesToSchedule(t *testing.T) {
	text := "верни прежнюю дату"
	for _, intent := range []string{"daily_on", "change_group", "note", "lesson_room", "schedule"} {
		a := analysis(phrase(text, intent))
		for _, value := range []string{"clarify", "revise", "accept", "unexpected"} {
			a.Review = value
			if a.valid([]rune(text)) != (intent == "schedule" && value == "clarify") {
				t.Fatalf("unexpected review %s for %s", value, intent)
			}
		}
	}
	a := analysis(phrase(text, "schedule", "date", "прежнюю дату"))
	a.Review = "clarify"
	if a.valid([]rune(text)) {
		t.Fatal("clarification with slots")
	}
}

func TestRecheckPreservesGroup(t *testing.T) {
	text := "сколько в пятницу по геометрии"
	a := analysis(phrase(text, "schedule", "date", "в пятницу", "subject", "геометрии"))
	a.Review, a.Relation, a.Question = "recheck", "follow", "count"
	a.Confidence, a.QuestionConfidence = .99, .98
	a.Tracking = &Tracking{"keep", "set", "set"}
	if !a.valid([]rune(text)) {
		t.Fatal(a)
	}
	a.Tracking.Group = "back"
	if a.valid([]rune(text)) {
		t.Fatal("unexpected group change")
	}
}
