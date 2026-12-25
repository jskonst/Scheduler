package assistant

import (
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

func (m DayMemory) correction(text string, now time.Time) (DayRequest, bool) {
	words := strings.Fields(text)
	if len(words) < 2 || len(words) > 14 || strings.HasPrefix(text, "/") {
		return DayRequest{}, false
	}
	key := " " + searchtext.TokenKey(text) + " "
	if contains(key, " или ", " либо ", " подпи", " отпиш", " основн", " смен", " поменяй групп",
		" переведи", " привяз", " регистра", " напомин", " напомн", " перенес", " отмен",
		" кабинет", " аудитор", " предмет", " преподав", " домаш", " задач", " замет",
		" расписан", " учеб", " заняти", " пар ", " пары ", " пару ", " первая ", " последн",
		" сколько ", " обед", " окна ", " рассыл", " следующ", " прошл", " в эту ", " в этот ",
		" добав", " удал", " запиш", " запис", " отправ", " присыл", " отключ", " включ", " постав", " сним", " замени ") {
		return DayRequest{}, false
	}
	wrong := contains(key, " перепут", " ошибся", " ошиблась", " ошибоч", " ошибка ", " по ошибке ", " передумал",
		" попутал", " напут", " оговор", " опечат", " неправил", " неверн", " не ту ", " не тот ",
		" не та ", " не эту ", " не эта ", " другая цифр", " на конце ", " день запроса ", " дату запроса ",
		" на самом деле ", " в моем вопросе ", " в моем запросе ", " не про эту группу ")
	if !wrong && !contains(key, " вместо ") {
		return DayRequest{}, false
	}
	var groups, dates []string
	for _, raw := range words {
		word := strings.Trim(raw, "!?.,:;«»()")
		if word == "" {
			continue
		}
		lower := searchtext.Normalize(word)
		if _, ok := dateOffset(lower, now); ok && lower != "сейчас" {
			dates = append(dates, lower)
		} else if searchtext.LooksLikeGroup(word) {
			groups = append(groups, word)
		}
	}
	if len(groups) != 0 && len(dates) != 0 {
		return DayRequest{}, false
	}
	groupCue := contains(key, " групп", " номер групп", " букв", " цифр")
	dateCue := contains(key, " дат", " день ", " днем ", " дня ", " число ")
	if len(groups)+len(dates) == 0 {
		if wrong && (m.Question.Kind == "gaps" || m.Question.Kind == "lunch") &&
			contains(key, " длительност", " продолжительност") && !contains(key, " минут", " часа", " полчас") && !dateCue && !strings.ContainsAny(key, "0123456789") {
			return DayRequest{contextual: true, conflict: "ask_minutes"}, true
		}
		if !wrong || groupCue == dateCue || strings.ContainsAny(key, "0123456789") {
			return DayRequest{}, false
		}
		if groupCue {
			return DayRequest{contextual: true, conflict: "ask_group"}, true
		}
		if m.Question.Kind != "next" && m.Question.Kind != "current" {
			return DayRequest{contextual: true, conflict: "ask_date"}, true
		}
		return DayRequest{}, false
	}
	values := dates
	if len(groups) > 0 {
		values = groups
	} else if m.Question.Kind == "next" || m.Question.Kind == "current" {
		return DayRequest{}, false
	}
	r := DayRequest{follow: true, contextual: true, ellipsis: true}
	value := values[0]
	switch {
	case len(values) == 1 && wrong && !contains(key, " вместо ", " не "+searchtext.TokenKey(value)+" ", " не на ", " не в ", " не у ", " не для "):
	case len(values) == 2 && wrong && contains(key, " по ошибке ", " ошибочно ") && contains(key, " хотел", " имел"):
		r.discard, value = values[0], values[1]
	case len(values) == 2 && contains(key, " вместо "):
		r.discard = values[1]
		if strings.Index(key, " вместо ") < strings.Index(key, " "+searchtext.TokenKey(value)+" ") {
			r.discard, value = values[0], values[1]
		}
	default:
		return DayRequest{}, false
	}
	if len(groups) != 0 {
		r.group = value
	} else {
		r.date = value
	}
	if r.discard != "" && !r.replaces(m, now) {
		return DayRequest{}, false
	}
	return r, true
}
