package assistant

import (
	"testing"
	"time"
)

func TestLessonTotals(t *testing.T) {
	for _, tc := range []struct{ text, want string }{
		{" общее количество занятий на четверг ", "count"},
		{" число лекций по всем дисциплинам ", "count"},
		{" количество часов за день ", "span"},
		{" не количество пар а их длительность ", "span"},
	} {
		req := DayRequest{question: Question{Kind: "span"}}
		req.refineTopic(tc.text)
		if req.question.Kind != tc.want {
			t.Errorf("%s => %+v", tc.text, req.question)
		}
	}
}

func TestSubjectFilterKeepsDialogueHistory(t *testing.T) {
	for _, text := range []string{"покажи расписание с тем же фильтром на пятницу", "расписание по этой дисциплине у 4/110", "смени предмет на биологию", "сними фильтр и покажи расписание"} {
		if !useDialogueHistory(text, "free") || useDialogueHistory(text, "setup") || useDialogueHistory(text, "lesson") {
			t.Error(text)
		}
	}
	for _, text := range []string{"покажи расписание", "смени группу", "расписание на завтра", "отмени пару по этой дисциплине"} {
		if useDialogueHistory(text, "free") {
			t.Error(text)
		}
	}
}

func TestClearingSubjectDoesNotRecallEarlierGroup(t *testing.T) {
	now := dialogueClock()
	m := Answer{Date: now}.Memory("МК-46", Question{Subject: "Логика"}, now)
	req := DayRequest{reference: 3, follow: true, fullDay: true, ellipsis: true, date: "завтра"}
	req.refineTopic(" без фильтра все занятия для прежней группы ")
	if req.reference != 3 {
		t.Fatal(req)
	}
	req.refineTopic(" снимаем фильтр и смотрим все занятия завтра ")
	q, ok := req.Resolve(now, m)
	if !ok || q.Group != m.Group || q.Question.Subject != "" || q.Offset != 1 {
		t.Fatal(q)
	}
}

func TestContrastsPreserveTheRightQuestion(t *testing.T) {
	now := dialogueClock()
	m := Answer{Date: now.AddDate(0, 0, 4)}.Memory("ИС-01", Question{Kind: "lunch", Minutes: 25}, now)
	for _, tc := range []struct {
		text, want string
	}{
		{"я спрашивал про окно, а не про столовую и обед", "gaps"},
		{"меня интересует начало занятий, а не последняя пара", "first"},
		{"я хотел узнать число пар, не про перерыв", "count"},
	} {
		a := analysis(phrase(tc.text, "schedule"))
		a.Question, a.QuestionConfidence = "lunch", .93
		req, ok := m.Parse(t.Context(), stubParser{a}, tc.text, now)
		q, resolved := req.Resolve(now, m)
		if !ok || !resolved || q.Group != m.Group || q.Offset != 4 || q.Question.Kind != tc.want || q.Question.Minutes != 0 {
			t.Errorf("%s => %+v", tc.text, q)
		}
	}
}

func TestDurationCorrectionAndClarification(t *testing.T) {
	now := dialogueClock()
	m := Answer{Date: now.AddDate(0, 0, 1)}.Memory("ПМ-20", Question{Kind: "lunch", Minutes: 26}, now)
	for _, text := range []string{"неправильно ввёл, сорок одна минута нужна", "оговорился со временем, надо двадцать четыре минуты", "нужно напоминание за 25 минут"} {
		if req, ok := m.correction(text, now); ok {
			t.Errorf("%q must reach the parser, got %+v", text, req)
		}
	}
	r, ok := m.FollowUp("на то же время, на 26 минут", now)
	q, resolved := r.Resolve(now, m)
	if !ok || !resolved || q.Question != m.Question || q.Group != m.Group || q.Offset != 1 {
		t.Fatal(q)
	}
	r, ok = m.FollowUp("на то же время, на 39 минут", now)
	q, resolved = r.Resolve(now, m)
	if !ok || resolved || q.Pending != "minutes" || q.doubt.Choices != [2]string{"26", "39"} {
		t.Fatal(q)
	}
	m, _ = m.Clarify(q, now)
	r, ok = m.FollowUp("новое, второй вариант", now)
	q, resolved = r.Resolve(now, m)
	if !ok || !resolved || q.Question.Minutes != 39 || q.Group != m.Group || q.Offset != 1 {
		t.Fatal(q)
	}
	if _, ok := m.FollowUp("новое, первый вариант", now); ok {
		t.Fatal("inconsistent choice")
	}
	if _, ok := m.FollowUp("новое, второй вариант", now.Add(time.Hour)); ok {
		t.Fatal("expired choice")
	}
}

func TestNoPhantomSubjectBetweenLessons(t *testing.T) {
	now := dialogueClock()
	query := "найди запланированный обед"
	a := analysis(phrase(query, "schedule", "subject", "запланированный"))
	a.Question, a.QuestionConfidence = "lunch", .99
	q, ok := RecognizeDay(t.Context(), stubParser{a}, query)
	if !ok || q.Question != (Question{Kind: "lunch"}) {
		t.Fatal(q)
	}
	for _, kind := range []string{"lunch", "gaps", "first"} {
		m := Answer{Date: now}.Memory("ТН-16", Question{Kind: kind, Subject: "Алгебра"}, now)
		if (m.Question.Subject == "") != (kind != "first") {
			t.Fatal(m)
		}
	}
}

func TestOutsideRequestsDoNotAdvanceSchedule(t *testing.T) {
	for _, query := range []string{"какая цена на обед", "сколько стоит обед в столовой", "напиши за меня курсовую"} {
		if !outsideTimetable(query) {
			t.Error(query)
		}
	}
	for _, query := range []string{"во сколько стоит обед", "когда у нас перерыв на обед", "хочу записать лабораторную"} {
		if outsideTimetable(query) {
			t.Error(query)
		}
	}
}
