package assistant

import (
	"strconv"
	"strings"
	"time"
	"unicode"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type Question struct {
	Kind      string
	Minutes   int
	Subject   string
	Catalog   bool `json:",omitempty"`
	LookAhead bool
	LessonAt  string `json:",omitempty"`
}

func (q Question) Specific() bool {
	return q.Kind != "" || q.Subject != ""
}

func shortFollowUp(words []string) bool {
	for _, word := range words {
		switch word {
		case "а", "если", "бы", "тогда", "ну", "и", "еще", "аналогично", "теперь", "пожалуйста", "у", "в", "во", "на", "для", "меня", "нас", "мое", "моей", "мою", "моих", "них", "ним", "группы", "группу", "группе", "то", "тот", "так", "же", "ту", "дату", "день", "этот", "самое":
		default:
			return false
		}
	}
	return true
}

var minuteWords = map[string]int{
	"одной": 1, "двух": 2, "трех": 3, "четырех": 4, "пяти": 5, "шести": 6, "семи": 7, "восьми": 8, "девяти": 9,
	"десяти": 10, "одиннадцати": 11, "двенадцати": 12, "тринадцати": 13, "четырнадцати": 14, "пятнадцати": 15, "шестнадцати": 16,
	"семнадцати": 17, "восемнадцати": 18, "девятнадцати": 19, "двадцати": 20, "тридцати": 30, "сорока": 40, "пятидесяти": 50,
	"шестидесяти": 60, "семидесяти": 70, "восьмидесяти": 80, "девяноста": 90,
	"одну": 1, "одна": 1, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
	"десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15,
	"шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
	"двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
}

func minuteSpan(text []rune, slot Slot) string {
	value := string(text[slot.Start:slot.End])
	n := minuteWords[searchtext.Normalize(value)]
	if n >= 20 {
		end := slot.End
		for end < len(text) && unicode.IsSpace(text[end]) {
			end++
		}
		start := end
		for end < len(text) && unicode.IsLetter(text[end]) {
			end++
		}
		if units := minuteWords[searchtext.Normalize(string(text[start:end]))]; units > 0 && units < 10 {
			return string(text[slot.Start:end])
		}
	}
	if n > 0 && n < 10 {
		start := slot.Start
		for start > 0 && unicode.IsSpace(text[start-1]) {
			start--
		}
		end := start
		for start > 0 && unicode.IsLetter(text[start-1]) {
			start--
		}
		if minuteWords[searchtext.Normalize(string(text[start:end]))] >= 20 {
			return string(text[start:slot.End])
		}
	}
	return value
}

func durationMinutes(value string) (int, bool) {
	text := searchtext.Normalize(value)
	switch text {
	case "полчаса", "пол часа", "полчасика":
		return 30, true
	case "час":
		return 60, true
	case "полтора часа":
		return 90, true
	}
	for _, suffix := range []string{" минут", " минуты", " минуту", " минута", " мин", " мин."} {
		if strings.HasSuffix(text, suffix) {
			text = strings.TrimSuffix(text, suffix)
			break
		}
	}
	if n, ok := minuteWords[text]; ok {
		return n, true
	}
	if first, second, ok := strings.Cut(text, " "); ok {
		tens, units := minuteWords[first], minuteWords[second]
		return tens + units, tens >= 20 && units > 0 && units < 10
	}
	n, err := strconv.Atoi(text)
	return n, err == nil && n > 0 && n <= 720
}

func (d DayQuery) Clarify(now time.Time) (DayMemory, string) {
	m := RememberDay(d.Group, now.AddDate(0, 0, d.Offset), now)
	m.Question, m.Pending = d.Question, d.Pending
	switch d.Pending {
	case "review":
		if d.subjectChoice {
			return DayMemory{}, "Какой предмет показать? Напишите, например, «только по физике» или «все пары». Пока оставил прежний запрос."
		}
		return DayMemory{}, reviewPrompt
	case "history":
		return DayMemory{}, "В недавнем диалоге нет предыдущего значения. Укажите группу, дату или предмет явно."
	case "date":
		return m, "Для расчёта нужен один день. Напишите «сегодня», «завтра», день недели или дату в формате ДД.ММ.ГГГГ."
	case "kind":
		options := "«начало», «конец», «количество», «перерывы», «обед»"
		if d.Offset == 0 {
			options += ", «текущая пара», «следующая пара»"
		}
		return m, "Что именно показать на " + now.AddDate(0, 0, d.Offset).Format("02.01.2006") + "? Напишите " + options + " или «всё расписание»."
	default:
		return DayMemory{}, ClarifyDay
	}
}

func replyText(text string) string {
	return strings.TrimPrefix(strings.TrimRight(searchtext.Normalize(text), "?.!"), "а ")
}

func asksAboutLesson(value string) bool {
	switch value {
	case "где она", "где будет", "где она будет", "в какой аудитории", "где", "кто ведет", "кто ее ведет", "кто будет вести", "когда она закончится", "во сколько она закончится", "когда закончится":
		return true
	}
	return false
}

func durationReply(value string) (int, bool) {
	if n, ok := durationMinutes(strings.TrimPrefix(value, "если ")); ok {
		return n, true
	}
	var parts []string
	unit := false
	for _, word := range strings.Fields(value) {
		word = strings.Trim(word, ",.?!")
		switch word {
		case "мин", "минут", "минуты", "минуту", "минута":
			if unit {
				return 0, false
			}
			unit = true
		case "ну", "мне", "бы", "хотя", "надо", "нужно", "нужны", "примерно", "около", "где-то", "если", "тогда", "давай", "лучше", "ровно", "хватит", "свободных", "минимум", "даже", "аж", "получится", "реально", "найти", "выкроить", "пожалуйста", "там", "на", "пересчитай":
		default:
			parts = append(parts, word)
		}
	}
	if !unit || len(parts) == 0 || len(parts) > 2 {
		return 0, false
	}
	return durationMinutes(strings.Join(parts, " "))
}

func (m DayMemory) FollowUp(text string, now time.Time) (DayRequest, bool) {
	if !m.active(now) {
		return DayRequest{}, false
	}
	if m.Awaiting.Field != "" {
		return m.Awaiting.reply(text, now)
	}
	value := replyText(text)
	r := DayRequest{follow: true}
	if m.Pending == "date" {
		if _, ok := dateOffset(value, now); ok {
			r.date, r.question = value, m.Question
			return r, true
		}
		return DayRequest{}, false
	}
	if correction, ok := m.correction(text, now); ok && !m.delayedCorrection(text) {
		return correction, true
	}
	if contains(value, "верн", "возвращ", "обратно", "назад") {
		if req, ok := returnToLesson(value, *m.history(now)); ok {
			return req, true
		}
	}
	if who, live := strings.CutSuffix(value, " сейчас"); live {
		switch who {
		case "у нас", "у меня", "у моей группы", "у нашей группы", "в моей группе", "в нашей группе":
			r.own = true
		case "у них", "в их группе", "у их группы":
			r.other = true
		default:
			return DayRequest{}, false
		}
		r.question.Kind = "current"
		return r, true
	}
	if m.Question.Kind == "lunch" || m.Question.Kind == "gaps" {
		if before, after, found := strings.Cut(value, ","); found && m.Question.Minutes > 0 &&
			contains(before, "то же время", "столько же", "прежнюю длительность", "время такое же") {
			if n, ok := durationReply(strings.TrimSpace(after)); ok {
				return DayRequest{contextual: true, conflict: "check_minutes", values: [2]string{strconv.Itoa(n)}}, true
			}
		}
		minutes, ok := durationReply(value)
		if ok && (m.Pending == "minutes" || minutes >= 8 || strings.Contains(value, "мин")) {
			r.question = m.Question
			r.question.Minutes = minutes
			return r, true
		}
	}
	if m.Pending == "kind" || m.Pending == "" || m.Pending == "minutes" {
		if asksAboutLesson(value) {
			if m.LessonAt == "" {
				r.askKind = true
			} else {
				r.question = m.Question
				r.question.LessonAt = m.LessonAt
			}
			return r, true
		}
		if _, ok := dateOffset(value, now); ok && value != "сейчас" && m.Pending != "kind" && m.Question.Kind != "current" && m.Question.Kind != "next" {
			r.date, r.ellipsis, r.contextual = value, true, true
			return r, true
		}
		reply, ok := questionReply(value, r)
		if ok && m.Question.Subject != "" {
			switch reply.question.Kind {
			case "count", "first", "last", "span":
				reply.question.Subject = m.Question.Subject
				reply.question.Catalog = m.Question.Catalog
			}
		}
		return reply, ok
	}
	return DayRequest{}, false
}

func questionReply(value string, r DayRequest) (DayRequest, bool) {
	switch value {
	case "текущая пара", "текущая", "сейчас", "текущую", "текущую пару":
		r.question.Kind = "current"
	case "следующая пара", "следующая", "следующую", "следующую пару":
		r.question.Kind = "next"
	case "начало", "первая", "первая пара", "первую", "первую пару", "первое занятие", "начало пар", "начало дня":
		r.question.Kind = "first"
	case "конец", "последняя", "последняя пара", "последнюю", "последнюю пару", "последнее занятие", "конец пар", "конец дня":
		r.question.Kind = "last"
	case "начало и конец", "со скольки до скольки":
		r.question.Kind = "span"
	case "сколько", "количество", "сколько пар", "количество пар", "количество занятий", "сколько занятий", "число пар", "количество всех пар":
		r.question.Kind = "count"
	case "перерывы", "окна", "окно":
		r.question.Kind = "gaps"
	case "обед", "на обед":
		r.question.Kind = "lunch"
	case "все расписание", "целиком", "все пары", "расписание", "расписание целиком", "все":
	default:
		return DayRequest{}, false
	}
	return r, true
}
