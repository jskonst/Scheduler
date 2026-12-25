package assistant

import (
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
)

func TestAnswersUseUniversityTimeAndRealIntervals(t *testing.T) {
	now := time.Date(2026, 12, 24, 10, 5, 0, 0, time.FixedZone("MSK", 3*3600))
	key := helpers.NormalizeDate(now)
	days := map[time.Time][]domain.Lesson{key: {
		{Subject: "Анализ", TimeStart: "13:00", TimeEnd: "14:30", Teacher: "Иванов", GroupName: "МТ-16"},
		{Subject: "Алгебра", TimeStart: "08:00:00", TimeEnd: "09:30:00", Room: "В-17"},
		{Subject: "Физика", TimeStart: "08:00", TimeEnd: "09:30", Room: "В-18"},
		{Subject: "Физра", TimeStart: "09:20", TimeEnd: "10:00"},
		{Subject: "Теория", TimeStart: "10:15", TimeEnd: "12:05"},
		{Subject: "Вложенная", TimeStart: "10:25", TimeEnd: "10:45"},
	}}
	for _, tc := range []struct {
		q        Question
		teaching bool
		want     []string
		reject   string
	}{
		{Question{Kind: "count"}, false, []string{"Всего пар — 5", "один раз"}, "6."},
		{Question{Kind: "first"}, false, []string{"Алгебра", "В-17", "В-18"}, "Физра"},
		{Question{Kind: "last"}, true, []string{"Анализ", "МТ-16", "14:30"}, "Иванов"},
		{Question{Kind: "last"}, false, []string{"Анализ", "Иванов"}, "МТ-16"},
		{Question{Kind: "span"}, false, []string{"08:00", "14:30"}, "09:30"},
		{Question{Kind: "gaps"}, false, []string{"10:00–10:15", "12:05–13:00", "55 мин"}, "10:45–13:00"},
		{Question{Kind: "lunch", Minutes: 10}, false, []string{"Да", "10:05–10:15"}, "10:00–10:15"},
		{Question{Kind: "gaps", Subject: "Алгебра"}, false, []string{"12:05–13:00"}, "09:30–13:00"},
		{Question{Kind: "lunch", Minutes: 56}, false, []string{"не хватит", "55 мин"}, "Да,"},
		{Question{Kind: "current"}, false, []string{"Сейчас занятий нет", "10:15"}, "Вложенная"},
		{Question{Kind: "next"}, false, []string{"через 10 мин", "Теория"}, "Вложенная"},
		{Question{Subject: "алгебра"}, false, []string{"Алгебра", "08:00"}, "Физика"},
		{Question{Subject: "химия"}, false, []string{"Не нашёл этот предмет"}, "Теория"},
		{Question{Subject: "Химия", Catalog: true}, false, []string{"занятий по дисциплине «Химия» нет"}, "Проверьте название"},
	} {
		got := tc.q.Answer(days, now, now, tc.teaching)
		for _, phrase := range tc.want {
			if !strings.Contains(got.Text, phrase) || strings.Contains(got.Text, tc.reject) {
				t.Errorf("%+v => %q", tc, got.Text)
			}
		}
	}
	q := Question{Kind: "current"}
	if text := q.Answer(days, now, now.Add(10*time.Minute), false).Text; !strings.Contains(text, "Теория") {
		t.Fatal(text)
	}
	if text := q.Answer(days, now, now.Add(2*time.Hour), false).Text; strings.Contains(text, "Теория") {
		t.Fatal(text)
	}
	if days[key][0].Subject != "Анализ" {
		t.Fatal("mutated input")
	}
}

func TestNextAndEmptyDay(t *testing.T) {
	now := time.Date(2027, 1, 1, 23, 50, 0, 0, time.FixedZone("local", -6*3600))
	date := now.AddDate(0, 0, 2)
	days := map[time.Time][]domain.Lesson{helpers.NormalizeDate(date): {{Subject: "Экзамен", TimeStart: "09:00", TimeEnd: "11:00"}}}
	q := Question{Kind: "next", LookAhead: true}
	answer := q.Answer(days, now, now, false)
	if !answer.Date.Equal(date) || !strings.Contains(answer.Text, "Экзамен") {
		t.Fatal(answer)
	}
	q.LookAhead = false
	if text := q.Answer(days, now, now, false).Text; !strings.Contains(text, "нет занятий") {
		t.Fatal(text)
	}
	for _, kind := range []string{"count", "lunch", "first", "last", "current", "span", "gaps"} {
		q.Kind = kind
		if got := q.Answer(days, now, now, false); got.Text != "На этот день занятий нет." || got.Pending != "" {
			t.Fatal(got)
		}
	}
	q.Kind = "gaps"
	if text := q.Answer(days, date, now, false).Text; !strings.Contains(text, "времени между занятиями нет") {
		t.Fatal(text)
	}
	days[helpers.NormalizeDate(date)][0].TimeEnd = "08:30"
	if text := q.Answer(days, date, now, false).Text; !strings.Contains(text, "без точного времени") {
		t.Fatal(text)
	}
}

func TestLessonFollowUpAfterStart(t *testing.T) {
	now := time.Date(2026, 12, 31, 9, 59, 0, 0, time.UTC)
	date := helpers.NormalizeDate(now)
	days := map[time.Time][]domain.Lesson{date: {
		{Subject: "Химия", TimeStart: "10:00", TimeEnd: "11:30", Room: "201"},
		{Subject: "Физика", TimeStart: "12:00", TimeEnd: "13:30", Room: "405"},
	}}
	q := Question{Kind: "next", LookAhead: true}
	m := q.Answer(days, date, now, false).Memory("4/450", q, now)
	now = now.Add(2 * time.Minute)
	days[date][0].Room = "302"
	r, ok := m.FollowUp("а в какой аудитории?", now)
	if !ok {
		t.Fatal(m)
	}
	d, ok := r.Resolve(now, m)
	if !ok || d.Group != "4/450" || d.Offset != 0 || d.Question.LookAhead {
		t.Fatal(d)
	}
	answer := d.Question.Answer(days, date, now, false)
	if !strings.Contains(answer.Text, "302") || strings.Contains(answer.Text, "405") {
		t.Fatal(answer)
	}
	days[date] = days[date][1:]
	if text := d.Question.Answer(days, date, now, false).Text; !strings.Contains(text, "больше нет") {
		t.Fatal(text)
	}
}

func TestLunchDialogue(t *testing.T) {
	now := time.Date(2026, 12, 21, 11, 45, 0, 0, time.UTC)
	date := now.AddDate(0, 0, 1)
	days := map[time.Time][]domain.Lesson{helpers.NormalizeDate(date): {
		{TimeStart: "08:20", TimeEnd: "09:50"},
		{TimeStart: "10:30", TimeEnd: "12:00"},
	}}
	q := Question{Kind: "lunch"}
	answer := q.Answer(days, date, now, false)
	if answer.Pending != "minutes" || !strings.Contains(answer.Text, "40 мин") {
		t.Fatal(answer)
	}
	m := answer.Memory("3/119", q, now)
	for _, text := range []string{"30", "полчаса", "а если 30 минут?"} {
		request, ok := m.FollowUp(text, now)
		if !ok {
			t.Fatal(text)
		}
		d, ok := request.Resolve(now, m)
		if !ok || d.Group != "3/119" || d.Offset != 1 || d.Question.Minutes != 30 {
			t.Fatal(d)
		}
		if got := d.Question.Answer(days, date, now, false); got.Pending != "" || !strings.Contains(got.Text, "09:50–10:30") {
			t.Fatal(got)
		}
	}
	for _, text := range []string{"тридцать пять минут", "а если тридцать пять?", "35 мин."} {
		if req, ok := m.FollowUp(text, now); !ok || req.question.Minutes != 35 {
			t.Error(text, req)
		}
	}
	for _, s := range []string{"-7", "0", "30 или 40", "двадцать тридцать", "/start", "поставь напоминание за 30 минут"} {
		if _, ok := m.FollowUp(s, now); ok {
			t.Fatal(s)
		}
	}
	if _, ok := m.FollowUp("30", now.Add(conversationTTL)); ok {
		t.Fatal("expired")
	}
	tomorrow := "а завтра?"
	a := analysis(phrase(tomorrow, "schedule", "date", "завтра"))
	a.Question = "day"
	a.QuestionConfidence = .99
	follow, ok := ParseDay(t.Context(), stubParser{a}, tomorrow)
	if !ok {
		t.Fatal(tomorrow)
	}
	d, ok := follow.Resolve(now, m)
	if !ok || d.Question != q || d.Group != "3/119" || d.Offset != 1 {
		t.Fatal(d)
	}
}

func TestGeneralDayAndFollowUp(t *testing.T) {
	now := time.Date(2026, 12, 21, 12, 0, 0, 0, time.UTC)
	text := "покажи расписание"
	a := analysis(phrase(text, "schedule"))
	a.Question, a.QuestionConfidence = "day", .97
	r, ok := ParseDay(t.Context(), stubParser{a}, text)
	d, valid := r.Resolve(now, DayMemory{})
	if !ok || !valid || d != (DayQuery{}) {
		t.Fatal(d)
	}
	m := RememberDay("3/137", now, now)
	m.Question.Kind = "count"
	text = "А если в среду?"
	a.Actions[0] = phrase(text, "schedule", "date", "в среду")
	r, ok = ParseDay(t.Context(), stubParser{a}, text)
	d, valid = r.Resolve(now, m)
	if !ok || !valid || d.Group != "3/137" || d.Offset != 2 || d.Question.Kind != "count" {
		t.Fatal(d)
	}
}

func TestMissingLessonContext(t *testing.T) {
	now := time.Date(2026, 12, 21, 10, 5, 0, 0, time.UTC)
	text := "а где она?"
	a := analysis(phrase(text, "schedule"))
	a.Question, a.QuestionConfidence = "gaps", .8
	r, ok := ParseDay(t.Context(), stubParser{a}, text)
	if !ok {
		t.Fatal(text)
	}
	d, resolved := r.Resolve(now, DayMemory{})
	if resolved || d.Pending != "kind" {
		t.Fatal(d)
	}
	m, prompt := d.Clarify(now)
	if !strings.Contains(prompt, "текущая пара") {
		t.Fatal(prompt)
	}
	r, ok = m.FollowUp("текущая пара", now)
	d, resolved = r.Resolve(now, m)
	if !ok || !resolved || d.Question.Kind != "current" || d.Offset != 0 {
		t.Fatal(d)
	}
}

func TestQuestionClarification(t *testing.T) {
	now := time.Date(2026, 12, 21, 10, 0, 0, 0, time.UTC)
	first := DayRequest{date: "на неделю", group: "4/119", question: Question{Kind: "count"}}
	query, ok := first.Resolve(now, DayMemory{})
	if ok {
		t.Fatal("ambiguous day")
	}
	m, prompt := query.Clarify(now)
	if !strings.Contains(prompt, "один день") {
		t.Fatal(prompt)
	}
	for text, offset := range map[string]int{"а в эту среду?": 2, "в следующую среду": 9, "на 04.01.2027": 14, "в прошлую пятницу": -3, "25.12.26": 4} {
		req, ok := m.FollowUp(text, now)
		day, valid := req.Resolve(now, m)
		if !ok || !valid || day.Offset != offset || day.Question.Kind != "count" || day.Group != "4/119" {
			t.Error(text, day)
		}
	}
	for _, invalid := range []string{"31.02.2027", "02.01", "01.01.1800", "в четверг или пятницу"} {
		if _, ok := m.FollowUp(invalid, now); ok {
			t.Error(invalid)
		}
	}
	next, ok := m.FollowUp("пятница", now)
	if !ok {
		t.Fatal("date not accepted")
	}
	query, ok = next.Resolve(now, m)
	if !ok || query.Group != "4/119" || query.Offset != 4 || query.Question.Kind != "count" {
		t.Fatal(query)
	}
	text := "сколько пар у 4/119 завтра"
	a := analysis(phrase(text, "schedule", "group", "4/119", "date", "завтра"))
	a.Question = "count"
	a.QuestionConfidence = .38
	r, ok := ParseDay(t.Context(), stubParser{a}, text)
	if !ok {
		t.Fatal("clarification expected")
	}
	query, ok = r.Resolve(now, DayMemory{})
	if ok || query.Pending != "kind" {
		t.Fatal(query)
	}
	m, _ = query.Clarify(now)
	next, ok = m.FollowUp("количество", now)
	if !ok {
		t.Fatal("kind not accepted")
	}
	query, ok = next.Resolve(now, m)
	if !ok || query.Group != "4/119" || query.Offset != 1 || query.Question.Kind != "count" {
		t.Fatal(query)
	}
}
