package assistant

import (
	"strings"
	"unicode"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

func outsideTimetable(text string) bool {
	key := " " + searchtext.TokenKey(text) + " "
	price := contains(key, " цена ", " цены ", " цену ", " обойдет", " почем ", " стоимость", " денег ", " рубл") ||
		contains(key, " сколько стоит ", " сколько стоят ") && !contains(key, " во сколько ", " на сколько ")
	return price && contains(key, " обед", " столов", " буфет", " завтрак", " ланч") ||
		contains(key, " напиши ", " написать ", " сделай ", " решить ", " реши ", " выполнить ") &&
			contains(key, " за меня ", " за нас ", " вместо меня ") &&
			contains(key, " лабораторн", " курсов", " задач", " домаш", " лабу ", " реферат", " конспект")
}

func explicitTopic(phrase string) string {
	switch {
	case contains(phrase, " начал", " старт") && contains(phrase, " окончани", " конц", " завершени", " финиш"):
		return "span"
	case contains(phrase, " сколько всего пар ", " сколько всего заняти", " считаем пары ", " посчитай пары ", " посчитать пары ", " подсчет пар ", " число пар ", " числу пар "):
		return "count"
	case contains(phrase, " утренн", " с утра ", " начало учеб", " начало занят", " первой пар", " первую пар", " первой лекци", " самой ранн", " самая ранн", " первое занят"):
		return "first"
	case contains(phrase, " последнюю пар", " последней пар", " последняя пар", " конец занят", " конец учеб"):
		return "last"
	case contains(phrase, " окош", " окна ", " окно ", " окнам", " промежутк", " перерыв"):
		return "gaps"
	case contains(phrase, " обед", " поесть ", " пообед", " перекус"):
		return "lunch"
	}
	return ""
}

func returnToLesson(value string, h History) (DayRequest, bool) {
	words := searchtext.Tokens(value)
	returning, lesson := false, false
	for _, word := range words {
		switch word {
		case "вернемся", "вернись", "возвращаемся", "обратно", "назад":
			returning = true
		case "лекции", "паре", "занятию":
			lesson = true
		case "а", "кстати", "тогда", "давай", "пожалуйста", "снова", "к", "ко", "той", "тому", "самой", "самому",
			"первой", "первому", "последней", "последнему", "утренней", "утреннему", "ранней", "раннему":
		default:
			return DayRequest{}, false
		}
	}
	if !returning || !lesson {
		return DayRequest{}, false
	}
	first := contains(value, "перв", "утрен", "ранн")
	if first == strings.Contains(value, "последн") {
		return DayRequest{}, false
	}
	kind := "last"
	if first {
		kind = "first"
	}
	for i, topic := range h.Topics {
		if topic == kind {
			return DayRequest{contextual: true, follow: true, ellipsis: true, reference: i + 1, question: Question{Kind: kind}}, true
		}
	}
	return DayRequest{}, false
}

func contrast(text string, result Analysis) (DayRequest, bool) {
	phrase := " " + searchtext.TokenKey(text) + " "
	if contains(phrase, " или ", " либо ", " не у ", " групп", " напомн", " подпис", " вчера ", " завтра ", " послезавтра ", " сегодня ") {
		return DayRequest{}, false
	}
	for _, word := range strings.Fields(phrase) {
		if _, ok := weekday[word]; ok {
			return DayRequest{}, false
		}
	}
	left, right, ok := strings.Cut(phrase, " не ")
	if !ok {
		return DayRequest{}, false
	}
	wanted, rejected := explicitTopic(left+" "), explicitTopic(" "+right)
	if wanted == "" || rejected == "" || wanted == rejected || !contains(phrase, " спрашив", " хотел", " интересу", " имел", " говор", " имела ", " а не ") {
		return DayRequest{}, false
	}
	q := Question{Kind: wanted}
	source := []rune(text)
	for _, slot := range result.Actions[0].Slots {
		if slot.Name != "minutes" || q.Minutes != 0 || wanted != "lunch" && wanted != "gaps" {
			return DayRequest{}, false
		}
		n, ok := durationMinutes(minuteSpan(source, slot))
		if !ok {
			return DayRequest{}, false
		}
		q.Minutes = n
		for i := slot.Start; i < slot.End; i++ {
			source[i] = ' '
		}
	}
	if strings.IndexFunc(string(source), unicode.IsDigit) >= 0 {
		return DayRequest{}, false
	}
	return DayRequest{contextual: true, follow: true, question: q}, true
}

func (r *DayRequest) refineTopic(phrase string) {
	if r.question.Subject != "" || r.question.Minutes != 0 ||
		contains(phrase, " или ", " либо ", " не ", " то ли ", " между ", " верн", " повтор", " обратно ", " напомн") {
		return
	}
	switch {
	case r.reference != 0 && r.tracking == nil && r.fullDay &&
		contains(phrase, " без фильтра ", " убираем фильтр ", " убери фильтр ", " сними фильтр ", " снимаем фильтр ", " сбрось фильтр ") &&
		contains(phrase, " все пары ", " все занятия ", " все лекции ", " полное расписание ") &&
		!contains(phrase, " прошл", " предыдущ", " прежн", " исходн", " изначал", " как тогда ", " снова ", " назад "):
		r.reference, r.ellipsis, r.askKind = 0, false, false
	case contains(phrase, " без сокращен", " без пропуск", " весь список ", " полное расписан") && contains(phrase, " пары ", " заняти", " расписан"):
		r.question, r.askKind, r.fullDay = Question{}, false, true
	case contains(phrase, " сколько всего заняти", " сколько всего пар ", " считаем пары ", " посчитай пары ",
		" количество занятий ", " количество пар ", " количество лекций ", " число занятий ", " число пар ", " число лекций ") &&
		!contains(phrase, " окон ", " обед", " перерыв", " минут", " с утра ", " часов ", " длительност", " до конца "):
		r.question, r.askKind = Question{Kind: "count"}, false
	case (explicitTopic(phrase) == "span" || contains(phrase, " с какого до какого ", " со скольки до скольки ")) && !contains(phrase, " обед", " окн", " перерыв"):
		r.question, r.askKind = Question{Kind: "span"}, false
	case contains(phrase, " открывает учебный день ", " открывается день ", " начинается учебный день "):
		r.question, r.askKind = Question{Kind: "first"}, false
	case (r.date == "сейчас" || r.date == "сейчас-то") && contains(phrase, " предмет ", " за заняти", " за пара ", " по сетке ", " по график") &&
		!contains(phrase, " следующ", " потом ", " после ", " до конца "):
		r.date, r.question, r.askKind = "", Question{Kind: "current"}, false
	}
}
