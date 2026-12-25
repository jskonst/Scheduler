package main

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

func demoLessons() []domain.Lesson {
	return []domain.Lesson{
		{TimeStart: "08:00", TimeEnd: "09:30", Subject: "Математика", Room: "А-103", Teacher: "Иванова Е. А."},
		{TimeStart: "09:50", TimeEnd: "11:20", Subject: "Иностранный язык", Room: "Б-208", Teacher: "Климов Д. В."},
		{TimeStart: "12:10", TimeEnd: "13:40", Subject: "Физика", Room: "А-112", Teacher: "Соколова А. В."},
		{TimeStart: "14:00", TimeEnd: "15:30", Subject: "Информатика", Room: "В-205", Teacher: "Кузнецов М. С."},
	}
}

func lessons(group string, date time.Time) []domain.Lesson {
	if date.Weekday() == time.Sunday {
		return nil
	}
	slots := demoLessons()
	seed := int(date.Weekday())
	for _, r := range searchtext.TokenKey(group) {
		seed += int(r)
	}
	return slots[:2+seed%3]
}

func respond(parser assistant.Parser, m assistant.DayMemory, text string, now time.Time) (assistant.DayMemory, string) {
	switch strings.Trim(strings.ToLower(text), " !?.") {
	case "отмена", "/cancel":
		m.AwaitSubject = false
		return m, "Отменено."
	case "привет", "приветик", "добрый день", "здравствуйте", "хай":
		return m, "Привет! Сегодня " + now.Format("02.01.2006") + ". Спросите меня о расписании."
	}
	if strings.Contains(strings.ToLower(text), "по парам") {
		m = assistant.DayMemory{}
	}
	req, known := m.FollowUp(text, now)
	if !known {
		req, known = m.Parse(context.Background(), parser, text, now)
	}
	var q assistant.DayQuery
	if known {
		var ok bool
		q, ok = req.Resolve(now, m)
		if !ok {
			return m.Clarify(q, now)
		}
	} else {
		switch strings.ToLower(text) {
		case "сегодня", "/today":
		case "завтра", "/tomorrow":
			q.Offset = 1
		default:
			if len(strings.Fields(text)) == 1 && searchtext.LooksLikeGroup(text) && !strings.HasPrefix(text, "/") {
				q.Group = text
			} else {
				return m, "Не распознал вопрос о расписании. Например, «Сколько пар завтра у 4/148?»"
			}
		}
	}
	q.Question = m.SubjectHint(q.Question, text, now)
	group := q.Group
	if group == "" {
		group = "4/147"
	}
	date := now.AddDate(0, 0, q.Offset)
	days := map[time.Time][]domain.Lesson{}
	for d := date; !d.After(q.Question.Until(date)); d = d.AddDate(0, 0, 1) {
		days[helpers.NormalizeDate(d)] = lessons(group, d)
	}
	if q.Question.Subject != "" {
		var names []string
		for _, lesson := range demoLessons() {
			names = append(names, lesson.Subject)
		}
		checked, prompt, err := m.VerifySchedule(context.Background(), parser, "", text, q.Question, names, assistant.ScheduledSubjects(days, date))
		if err != nil {
			return m, "Не удалось проверить дисциплину."
		}
		if prompt.Text != "" {
			return m, prompt.Text
		}
		q.Question = checked
	}
	answer := assistant.Answer{Date: date}
	if q.Question.Specific() {
		answer = q.Question.Answer(days, date, now, false)
	} else {
		var lines []string
		for _, s := range days[helpers.NormalizeDate(date)] {
			lines = append(lines, fmt.Sprintf("%s–%s · %s · %s · %s", s.TimeStart, s.TimeEnd, s.Subject, s.Room, s.Teacher))
		}
		answer.Text = strings.Join(lines, "\n")
		if answer.Text == "" {
			answer.Text = "Занятий нет."
		}
	}
	return m.Repaired(q, now).Continue(answer, q.Group, q.Question, now).Observe(text, now), group + " · " + answer.Date.Format("02.01.2006") + "\n" + answer.Text
}
