package assistant

import (
	"context"
	"strings"
	"testing"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

var allowed = []University{{"chem", []string{"хим", "химе"}}, {"tech", []string{"политех"}}}

type catalogFixture []domain.Group

func fixtures() Directory {
	data := catalogFixture{
		{ID: "other", UniversityID: "tech", Name: "4/148", IsActive: true},
		{ID: "old", UniversityID: "chem", Name: "4/147", IsActive: true},
		{ID: "new", UniversityID: "chem", Name: "4/148", IsActive: true},
		{ID: "disabled", UniversityID: "chem", Name: "4/174"},
	}
	return Directory{data, data}
}

func (f catalogFixture) GetGroupByName(_ context.Context, university, name string) (*domain.Group, error) {
	for _, g := range f {
		if g.UniversityID == university && g.Name == name && g.IsActive {
			return &g, nil
		}
	}
	return nil, nil
}

func (f catalogFixture) FindActiveByName(_ context.Context, university, name string) ([]domain.Group, error) {
	var found []domain.Group
	for _, g := range f {
		if searchtext.CloseIdentifier(g.Name, name) {
			g.Suggested = true
			found = append(found, g)
		}
	}
	return found, nil
}

func (f catalogFixture) FindTeachers(_ context.Context, university, name string) ([]string, error) {
	var found []string
	if university == "chem" {
		for _, teacher := range []string{"Семёнов Алексей Викторович", "Семёнов Андрей Васильевич", "Семёнов Роман Иванович"} {
			if _, ok := searchtext.MatchTeacher(teacher, name); ok {
				found = append(found, teacher)
			}
		}
	}
	return found, nil
}

func analysis(actions ...Action) Analysis {
	return Analysis{Schema: 1, Version: strings.Repeat("1", 64), Confidence: .95, Actions: actions}
}

func phrase(text, intent string, fields ...string) Action {
	a := Action{Intent: intent, End: utf8.RuneCountInString(text)}
	for i := 0; i < len(fields); i += 2 {
		value := fields[i+1]
		pos := utf8.RuneCountInString(text[:strings.Index(text, value)])
		a.Slots = append(a.Slots, Slot{fields[i], pos, pos + utf8.RuneCountInString(value)})
	}
	return a
}

func TestScopedRegistration(t *testing.T) {
	d := fixtures()
	input := Request{Text: "Я студнт, учусь в химе, моя группа 4/174"}
	parsed := analysis(phrase(input.Text, "register", "role", "студнт", "university", "химе", "group", "4/174"))
	p, err := d.Preview(t.Context(), input, parsed, "tech", allowed)
	if err != nil || p.Decision != "clarify" || len(p.Actions) != 0 || len(p.Suggestions) != 1 || p.Suggestions[0].ID != "old" {
		t.Fatal(p, err)
	}
	d.Groups = append(d.Groups.(catalogFixture), domain.Group{ID: "exact", UniversityID: "chem", Name: "4/174", IsActive: true})
	p, err = d.Preview(t.Context(), input, parsed, "tech", allowed)
	if err != nil || p.Decision != "propose" || p.Group == nil || p.Group.ID != "exact" {
		t.Fatal(p, err)
	}
	for _, universities := range [][]University{allowed[1:], append(allowed, University{"dup", []string{"Химе"}})} {
		p, err = d.Preview(t.Context(), input, parsed, "tech", universities)
		if err != nil || p.Decision != "clarify" || p.Group != nil || len(p.Suggestions) > 0 {
			t.Fatal(p, err)
		}
	}
}

func TestAmbiguousSeparatorRequiresChoice(t *testing.T) {
	d := fixtures()
	d.Groups = append(d.Groups.(catalogFixture), domain.Group{ID: "dash", UniversityID: "chem", Name: "4-148", IsActive: true})
	for text, want := range map[string]string{"4/148": "new", "4-148": "dash", "4 148": ""} {
		p, err := d.Preview(t.Context(), Request{Text: text}, analysis(phrase(text, "schedule", "group", text)), "chem", allowed)
		if err != nil {
			t.Fatal(err)
		}
		if want == "" {
			if p.Decision != "clarify" || len(p.Suggestions) != 2 || p.Group != nil {
				t.Fatal(p)
			}
		} else if p.Decision != "view" || p.Group == nil || p.Group.ID != want {
			t.Fatal(p)
		}
	}
}

func TestPreviewDecisions(t *testing.T) {
	for _, tc := range []struct {
		text, intent, decision string
		slots                  []string
		teachers               int
	}{
		{"4/148", "schedule", "view", []string{"group", "4/148"}, 0},
		{"Не меняй группу, просто покажи 4/148", "schedule", "view", []string{"group", "4/148"}, 0},
		{"не меняй группу на 4/148", "change_group", "clarify", []string{"group", "4/148"}, 0},
		{"Я преподаватель, Семенов А. В.", "register", "clarify", []string{"teacher", "Семенов А. В."}, 2},
		{"Я преподаватель, Семенов Р.И.", "register", "propose", []string{"teacher", "Семенов Р.И."}, 1},
		{"найди А. В.", "teacher", "clarify", []string{"teacher", "А. В."}, 0},
		{"А где следующая?", "next_lesson", "clarify", nil, 0},
		{"Дома решу задачи", "unknown", "clarify", nil, 0},
		{"Запиши", "note", "clarify", nil, 0},
	} {
		t.Run(tc.text, func(t *testing.T) {
			a := analysis(phrase(tc.text, tc.intent, tc.slots...))
			p, err := fixtures().Preview(t.Context(), Request{Text: tc.text}, a, "chem", allowed)
			if err != nil || p.Decision != tc.decision || len(p.Teachers) != tc.teachers {
				t.Fatal(p, err)
			}
			if tc.decision == "view" && (p.Group == nil || p.Group.ID != "new") {
				t.Fatal(p)
			}
			a.Confidence = .25
			p, err = fixtures().Preview(t.Context(), Request{Text: tc.text}, a, "chem", allowed)
			if err != nil || p.Decision != "clarify" || len(p.Actions) > 0 {
				t.Fatal(p, err)
			}
		})
	}
}

func TestQuestionPreview(t *testing.T) {
	input := Request{Text: "что сейчас за занятие?"}
	a := analysis(phrase(input.Text, "next_lesson"))
	for _, test := range []struct {
		kind       string
		confidence float64
		want       string
	}{
		{"current", .94, "view"},
		{"next", .51, "clarify"},
		{"count", .98, "clarify"},
	} {
		a.Question, a.QuestionConfidence = test.kind, test.confidence
		p, err := fixtures().Preview(t.Context(), input, a, "chem", allowed)
		if err != nil || p.Decision != test.want {
			t.Fatal(test, p, err)
		}
	}
}

func TestLinkedActionsStayTogether(t *testing.T) {
	input := Request{Text: "Переведи на 4/148 и присылай в семь утра"}
	group := phrase("Переведи на 4/148", "change_group", "group", "4/148")
	daily := phrase(input.Text, "daily_on", "time", "семь утра")
	daily.Start = group.End + 1
	p, err := fixtures().Preview(t.Context(), input, analysis(group, daily), "chem", allowed)
	if err != nil || p.Decision != "propose" || len(p.Actions) != 2 || p.Group == nil || p.Group.ID != "new" {
		t.Fatal(p, err)
	}
	daily.Slots = nil
	p, err = fixtures().Preview(t.Context(), input, analysis(group, daily), "chem", allowed)
	if err != nil || p.Decision != "clarify" || len(p.Actions) != 0 {
		t.Fatal(p, err)
	}
}
