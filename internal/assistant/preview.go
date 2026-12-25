package assistant

import (
	"context"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
)

type Teachers interface {
	FindTeachers(context.Context, string, string) ([]string, error)
}

type Directory struct {
	Groups   catalog.GroupLookup
	Teachers Teachers
}

type University struct {
	ID      string
	Aliases []string
}

type Preview struct {
	Decision     string
	UniversityID string
	Group        *domain.Group
	Suggestions  []domain.Group
	Teachers     []string
	Actions      []Action
}

func (d Directory) Preview(ctx context.Context, input Request, analysis Analysis, current string, allowed []University) (Preview, error) {
	text := []rune(input.Text)
	if !analysis.valid(text) {
		return Preview{}, ErrProtocol
	}
	clarify := Preview{Decision: "clarify"}
	if analysis.Confidence < minConfidence || analysis.Question != "" && !analysis.clearQuestion() {
		return clarify, nil
	}
	values := map[string]string{}
	decision := "view"
	if len(analysis.Actions) > 1 {
		if len(analysis.Actions) != 2 {
			return clarify, nil
		}
		switch analysis.Actions[0].Intent + "+" + analysis.Actions[1].Intent {
		case "change_group+daily_on", "lesson_room+note", "daily_on+reminder":
		default:
			return clarify, nil
		}
	}
	for _, a := range analysis.Actions {
		switch a.Intent {
		case "schedule", "teacher", "export":
		case "next_lesson":
			if input.Context != "lesson" && analysis.Question == "" {
				return clarify, nil
			}
		case "unknown":
			return clarify, nil
		default:
			decision = "propose"
		}
		fields := make(map[string]bool, len(a.Slots))
		for _, s := range a.Slots {
			if _, exists := values[s.Name]; exists {
				return clarify, nil
			}
			values[s.Name] = string(text[s.Start:s.End])
			fields[s.Name] = true
		}
		if !complete(a.Intent, fields) {
			return clarify, nil
		}
	}
	if decision == "propose" {
		for _, word := range searchtext.Tokens(input.Text) {
			if word == "не" || word == "нет" || word == "отмена" || word == "передумал" {
				return clarify, nil
			}
		}
	}
	university := resolveUniversity(current, values["university"], allowed)
	if university == "" {
		return clarify, nil
	}
	p := Preview{Decision: decision, UniversityID: university, Actions: analysis.Actions}
	if query := values["group"]; query != "" {
		if d.Groups == nil {
			return clarify, nil
		}
		group, suggestions, err := catalog.LookupGroup(ctx, d.Groups, university, query)
		if err != nil {
			return Preview{}, err
		}
		if group == nil {
			clarify.Suggestions = suggestions
			clarify.UniversityID = university
			return clarify, nil
		}
		p.Group = group
	}
	if query := values["teacher"]; query != "" {
		hasName := false
		for _, part := range searchtext.Tokens(query) {
			if utf8.RuneCountInString(part) > 1 {
				hasName = true
				break
			}
		}
		if d.Teachers == nil || !hasName {
			return clarify, nil
		}
		names, err := d.Teachers.FindTeachers(ctx, university, query)
		if err != nil {
			return Preview{}, err
		}
		if len(names) != 1 {
			clarify.Teachers = names
			clarify.UniversityID = university
			return clarify, nil
		}
		p.Teachers = names
	}
	return p, nil
}

func complete(intent string, fields map[string]bool) bool {
	switch intent {
	case "register":
		return fields["group"] != fields["teacher"]
	case "teacher":
		return fields["teacher"]
	case "change_group":
		return fields["group"]
	case "lesson_room":
		return fields["room"]
	case "note":
		return fields["note"]
	case "daily_on":
		return fields["time"]
	case "reminder":
		return fields["minutes"]
	default:
		return true
	}
}

func resolveUniversity(current, query string, allowed []University) string {
	match := ""
	query = searchtext.Normalize(query)
	for _, u := range allowed {
		ok := current == u.ID
		if query != "" {
			ok = searchtext.Normalize(u.ID) == query
			for _, name := range u.Aliases {
				if searchtext.Normalize(name) == query {
					ok = true
				}
			}
		}
		if ok {
			if match != "" && match != u.ID {
				return ""
			}
			match = u.ID
		}
	}
	return match
}
