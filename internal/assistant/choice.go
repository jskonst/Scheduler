package assistant

import (
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

func (c clarification) accept(value string, now time.Time) (DayRequest, bool) {
	r := DayRequest{contextual: true, follow: true, ellipsis: true}
	switch c.Field {
	case "date":
		r.date = searchtext.Normalize(value)
		_, ok := dateOffset(r.date, now)
		return r, ok
	case "group":
		r.group = conflictValue("group", value, now)
		return r, r.group != ""
	case "minutes":
		n, ok := durationMinutes(value)
		r.question.Minutes = n
		return r, ok
	case "kind":
		r.ellipsis = false
		return questionReply(searchtext.Normalize(value), r)
	}
	return DayRequest{}, false
}

func (c clarification) index(words []string) int {
	if c.Choices[0] == "" || c.Choices[1] == "" {
		return -1
	}
	index := -1
	for _, word := range words {
		previous := index
		switch word {
		case "из", "двух", "них", "вариант", "вариантов", "день", "дату", "дата", "группа", "группу", "групп", "этих", "номер", "длительность", "длительности", "значение", "время", "на", "как", "раньше":
			continue
		}
		switch word {
		case "1", "один", "первый", "первая", "первую", "первое", "первого":
			index = 0
		case "2", "два", "второй", "вторая", "вторую", "второе", "второго", "последний":
			index = 1
		case "старый", "старая", "старую", "старое", "прежний", "прежняя", "прежнюю", "прежнее", "прежней":
			if !c.Compared {
				return -1
			}
			index = 0
		case "новый", "новая", "новую", "новое", "новой":
			if !c.Compared {
				return -1
			}
			index = 1
		default:
			return -1
		}
		if previous != -1 && previous != index {
			return -1
		}
	}
	return index
}

func (c clarification) reply(text string, now time.Time) (DayRequest, bool) {
	if strings.HasPrefix(strings.TrimSpace(text), "/") {
		return DayRequest{}, false
	}
	value := strings.TrimSpace(text)
	switch replyText(value) {
	case "не знаю", "да", "нет", "не уверен", "повтори", "какие варианты", "не понял":
		return DayRequest{contextual: true, conflict: "repeat"}, true
	}
	words := strings.Fields(value)
	if len(words) > 9 {
		return DayRequest{}, false
	}
	var raw, keys []string
	for i, w := range words {
		w = strings.Trim(w, "?!.,:;«»")
		k := searchtext.Normalize(w)
		if k == "возьми" || c.Field == "date" && (k == "нужен" || k == "нужна" || k == "нужно" || k == "бери") {
			continue
		}
		switch k {
		case "", "а", "ну", "да", "давай", "пусть", "будет", "точнее", "именно", "точно", "тогда", "лучше", "конкретно", "пожалуйста", "наверное", "хочу", "просто", "выбираю", "интересует", "оставь", "оставляем", "остановимся", "все-таки", "же", "про", "имел", "имела", "виду", "конечно", "оставим", "возьмем", "берем", "плиз", "посмотри", "проверь":
			continue
		case "все":
			if i+1 < len(words) && searchtext.Normalize(words[i+1]) == "же" {
				continue
			}
		}
		raw, keys = append(raw, w), append(keys, k)
	}
	if i := c.index(keys); i >= 0 {
		return c.accept(c.Choices[i], now)
	}
	if len(keys) == 1 && c.Field != "minutes" && len(keys[0]) == 1 && keys[0] >= "0" && keys[0] <= "9" {
		return DayRequest{contextual: true, conflict: "repeat"}, true
	}
	if c.Field == "group" {
		for len(keys) > 1 {
			switch keys[0] {
			case "группа", "группу", "группы", "группе", "в", "для", "у", "на":
				raw, keys = raw[1:], keys[1:]
			default:
				return DayRequest{}, false
			}
		}
	}
	if c.Field == "minutes" {
		if minutes, ok := durationReply(strings.Join(keys, " ")); ok {
			return c.accept(strconv.Itoa(minutes), now)
		}
	}
	if c.Field == "date" && len(keys) == 2 && keys[1] == "день" {
		switch keys[0] {
		case "завтрашний":
			return c.accept("завтра", now)
		case "сегодняшний":
			return c.accept("сегодня", now)
		}
	}
	if c.Field == "kind" && len(keys) > 1 && keys[len(keys)-1] == "в" && strings.HasSuffix(replyText(text), "в виду") {
		raw = raw[:len(raw)-1]
	}
	return c.accept(strings.Join(raw, " "), now)
}
