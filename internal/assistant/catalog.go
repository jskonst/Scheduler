package assistant

import (
	"context"
	"encoding/hex"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant/discipline"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

func ScheduledSubjects(days map[time.Time][]domain.Lesson, date time.Time) []string {
	lessons := days[helpers.NormalizeDate(date)]
	names := make([]string, len(lessons))
	for i, lesson := range lessons {
		names[i] = lesson.Subject
	}
	return names
}

type CatalogRequest struct {
	Shorthand []discipline.Signals  `json:"shorthand,omitempty"`
	Rows      []discipline.Features `json:"catalog"`
	Evidence  []discipline.Evidence `json:"evidence,omitempty"`
}

type CatalogScores struct {
	Nicknames []float64   `json:"nicknames,omitempty"`
	Version   string      `json:"version"`
	Scores    [][]float64 `json:"scores"`
	Plans     []float64   `json:"plans,omitempty"`
}

type catalogRanker interface {
	Rank(context.Context, CatalogRequest) (CatalogScores, error)
}

func (c *Client) Rank(ctx context.Context, req CatalogRequest) (CatalogScores, error) {
	var result CatalogScores
	if err := c.post(ctx, req, &result); err != nil {
		return CatalogScores{}, err
	}
	if _, err := hex.DecodeString(result.Version); err != nil || len(result.Version) != 64 || result.Scores == nil {
		return CatalogScores{}, ErrProtocol
	}
	return result, nil
}

func (q Question) MatchesSubject(title string) bool {
	if q.Subject == "" {
		return true
	}
	if q.Catalog {
		return searchtext.TokenKey(title) == searchtext.TokenKey(q.Subject)
	}
	_, ok := searchtext.MatchDiscipline(title, q.Subject)
	return ok
}

func (m DayMemory) SubjectHint(q Question, text string, now time.Time) Question {
	q = q.WithSubjectHint(text)
	if q.Subject != "" || q.LessonAt != "" || q.Kind == "gaps" || q.Kind == "lunch" || !m.active(now) || !m.Question.Catalog || m.AwaitSubject {
		return q
	}
	key := " " + searchtext.TokenKey(text) + " "
	if contains(key, " по этому предмету ", " по этой дисциплине ", " по тому же предмету ", " по этой же дисциплине ") && !contains(key, " без ", " не ", " кроме ", " любые ", " или ", " все предметы ") {
		q.Subject, q.Catalog = m.Question.Subject, true
	}
	return q
}

func (q Question) WithSubjectHint(text string) Question {
	if q.LessonAt != "" {
		return q
	}
	hint := discipline.Hint(text)
	if hint == "" {
		return q
	}
	key := " " + searchtext.TokenKey(text) + " "
	if q.Minutes == 0 && contains(key, " сколько пар по ", " сколько занятий по ", " сколько лекций по ") && !contains(key, " обед", " минут", " часов", " окон", " перерыв", " до ", " после ", " или ") {
		q.Kind = "count"
		q.LookAhead = false
	}
	if q.Kind == "lunch" || q.Kind == "gaps" {
		return q
	}
	if q.Subject == "" || q.Catalog && !strings.Contains(key, " "+searchtext.TokenKey(q.Subject)+" ") {
		q.Subject, q.Catalog = hint, false
	}
	return q
}

func (m *DayMemory) VerifySubject(ctx context.Context, parser Parser, version, text string, q Question, names []string) (Question, Result, error) {
	return m.VerifySchedule(ctx, parser, version, text, q, names, nil)
}

func (m *DayMemory) VerifySchedule(ctx context.Context, parser Parser, version, text string, q Question, names, scheduled []string, universities ...string) (Question, Result, error) {
	if m.AwaitSubject && q.Catalog {
		return q, say("Сначала уточните дисциплину или напишите «отмена», чтобы вернуться к прежнему предмету."), nil
	}
	checked, prompt, err := checkSubject(ctx, parser, version, text, q, names, scheduled, universities...)
	if err == nil {
		m.AwaitSubject = prompt.Text != ""
	}
	return checked, prompt, err
}

func CheckSubject(ctx context.Context, parser Parser, version, text string, q Question, names []string) (Question, Result, error) {
	return checkSubject(ctx, parser, version, text, q, names, nil)
}

func checkSubject(ctx context.Context, parser Parser, version, text string, q Question, names, scheduled []string, universities ...string) (Question, Result, error) {
	if q.Subject == "" || q.Kind == "lunch" || q.Kind == "gaps" {
		q.Subject, q.Catalog = "", false
		return q, Result{}, nil
	}
	if len(names) == 0 {
		return q, say("Каталог дисциплин вуза пока недоступен. Попробуйте позже."), nil
	}
	if q.Catalog {
		for _, name := range names {
			if q.MatchesSubject(name) {
				q.Subject = name
				return q, Result{}, nil
			}
		}
		return q, say("Этой дисциплины больше нет в расписании вуза. Уточните название."), nil
	}
	items := discipline.Candidates(text, q.Subject, names)
	var scores [][]float64
	var evidence []discipline.Evidence
	var plans []float64
	var university string
	if len(universities) > 0 {
		university = universities[0]
	}
	readings := discipline.Readings(university, text, q.Subject, names, scheduled)
	var nicknames []float64
	if ranker, ok := parser.(catalogRanker); ok && (len(items) > 0 || len(readings) > 0) {
		input := CatalogRequest{Rows: make([]discipline.Features, len(items))}
		for _, reading := range readings {
			input.Shorthand = append(input.Shorthand, reading.X)
		}
		for i, item := range items {
			input.Rows[i] = item.X
		}
		if scheduled != nil && (q.Kind == "" || q.Kind == "day" || q.Kind == "first" || q.Kind == "last" || q.Kind == "count") {
			evidence = discipline.Ground(text, q.Subject, items, scheduled)
			input.Evidence = evidence
		}
		result, err := ranker.Rank(ctx, input)
		if err != nil {
			return q, Result{}, err
		}
		if version != "" && result.Version != version {
			return q, Result{}, ErrProtocol
		}
		scores, plans, nicknames = result.Scores, result.Plans, result.Nicknames
	}
	match, ok := discipline.Decide(items, scores)
	if ok && plans != nil {
		match, ok = discipline.Grounded(items, evidence, plans, match)
	}
	if ok && nicknames != nil {
		match, ok = discipline.Interpret(readings, nicknames, match)
	}
	if !ok {
		return q, Result{}, ErrProtocol
	}
	if match.Name != "" {
		q.Subject, q.Catalog = match.Name, true
		return q, Result{}, nil
	}
	if len(match.Options) > 0 {
		return q, numbered("Уточните дисциплину из расписания вуза.", match.Options), nil
	}
	return q, say("Не нашёл такую дисциплину в расписании вуза. Уточните название."), nil
}
