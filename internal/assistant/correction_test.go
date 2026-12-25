package assistant

import (
	"testing"
	"time"
)

func TestContextualReplacement(t *testing.T) {
	now := dialogueClock()
	day := now.AddDate(0, 0, 2)
	m := Answer{Date: day, LessonAt: "12:05"}.Memory("ТН-41", Question{Kind: "last"}, now)
	for _, tc := range []struct {
		text, group string
		offset      int
	}{
		{"На пятницу", "ТН-41", 4},
		{"я перепутала, вторник", "ТН-41", 1},
		{"вместо среды пятницу", "ТН-41", 4},
		{"МТ-91 вместо ТН-41", "МТ-91", 2},
		{"ой, опечатка в группе, ТН-49", "ТН-49", 2},
	} {
		req, ok := m.FollowUp(tc.text, now)
		got, resolved := req.Resolve(now, m)
		if !ok || !resolved || got.Group != tc.group || got.Offset != tc.offset || got.Question != m.Question {
			t.Errorf("%s => %+v %v %v", tc.text, got, ok, resolved)
		}
	}
	for _, text := range []string{"не завтра", "не та группа, ТН-45 или ТН-46", "вместо пятницы вторник", "вместо ТН-77 ТН-78", "ой ошибка, подпиши меня на ТН-45", "ошибся с датой, перенеси пару на пятницу", "напомни завтра", "что вместо среды", "я ошибся, переведи меня на 5/912", "/start"} {
		if _, ok := m.FollowUp(text, now); ok {
			t.Errorf("unexpected context switch for %q", text)
		}
	}
	if _, ok := m.FollowUp("на пятницу", now.Add(31*time.Minute)); ok {
		t.Fatal("stale memory")
	}
}

func TestPendingCorrectionKeepsTopic(t *testing.T) {
	now := dialogueClock()
	q := Question{Kind: "gaps", Minutes: 25}
	m := Answer{Date: now.AddDate(0, 0, 3)}.Memory("ТН-41", q, now)
	for _, tc := range []struct {
		text, field, reply, group string
		offset                    int
	}{
		{"неверно указал группу", "group", "посмотри у ТН-47", "ТН-47", 3},
		{"ошибся с датой", "date", "в пятницу конечно", "ТН-41", 4},
	} {
		req, ok := m.FollowUp(tc.text, now)
		got, resolved := req.Resolve(now, m)
		if !ok || resolved || got.Pending != tc.field {
			t.Fatal(tc.text, got)
		}
		next, _ := m.Clarify(got, now)
		reply, ok := next.FollowUp(tc.reply, now)
		got, resolved = reply.Resolve(now, next)
		if !ok || !resolved || got.Group != tc.group || got.Offset != tc.offset || got.Question != q {
			t.Error(tc.reply, got)
		}
	}
}

func TestDurationReplyIsScoped(t *testing.T) {
	now := dialogueClock()
	m := Answer{Date: now.AddDate(0, 0, 2)}.Memory("К-11", Question{Kind: "lunch", Minutes: 32}, now)
	for _, text := range []string{"хотя бы минут тридцать шесть", "примерно 36 мин", "36 минут хватит"} {
		r, ok := m.FollowUp(text, now)
		day, resolved := r.Resolve(now, m)
		if !ok || !resolved || day.Question.Minutes != 36 || day.Question.Kind != "lunch" || day.Group != m.Group || day.Offset != 2 {
			t.Error(text, day)
		}
	}
	for _, text := range []string{"отмени за 35 минут", "25 или 45 минут", "ещё 20 минут через 25 минут", "включи уведомления за 40 минут", "а где аудитория 35"} {
		if _, ok := m.FollowUp(text, now); ok {
			t.Error(text)
		}
	}
}
