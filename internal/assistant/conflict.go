package assistant

import (
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type clarification struct {
	Field    string
	Choices  [2]string
	Compared bool
}

func sameMethod(text string) bool {
	key := " " + searchtext.TokenKey(text) + " "
	return contains(key, " той же схеме ", " тому же принципу ", " той же логике ", " по аналогии ") &&
		!contains(key, " же групп", " прежн", " старой ", " или ", " либо ")
}

func (m DayMemory) alternatives(text string, source []rune, result Analysis) (DayRequest, bool) {
	key := " " + searchtext.TokenKey(text) + " "
	slots := result.Actions[0].Slots
	if !contains(key, " или ", " либо ", " то ли ") {
		if len(slots) == 0 && contains(key, " не про то ", " не о том ") {
			return DayRequest{contextual: true, conflict: "ask_kind"}, true
		}
		return DayRequest{}, false
	}
	if len(slots) == 2 && slots[0].Name == slots[1].Name {
		field := slots[0].Name
		if field == "group" || field == "date" || field == "minutes" && (m.Question.Kind == "lunch" || m.Question.Kind == "gaps") {
			result.Conflict = "ask_" + field
			return result.conflictRequest(source), true
		}
	}
	if len(slots) == 0 && (strings.Count(key, "либо ") >= 2 || strings.Count(key, "то ли ") >= 2) &&
		contains(key, " начал", " перв", " последн", " домой ", " перерыв", " обед", " длительност", " количеств") {
		return DayRequest{contextual: true, conflict: "ask_kind"}, true
	}
	return DayRequest{}, false
}

func (p Analysis) validConflict() bool {
	if p.Relation != "carry" || p.Confidence < minConfidence || !p.clearQuestion() {
		return false
	}
	mode, field, ok := strings.Cut(p.Conflict, "_")
	slots := p.Actions[0].Slots
	if !ok || len(slots) > 2 {
		return false
	}
	if field == "kind" {
		return mode == "ask" && len(slots) == 0
	}
	if field != "date" && field != "group" && field != "minutes" {
		return false
	}
	if field == "minutes" && p.Question != "lunch" && p.Question != "gaps" {
		return false
	}
	if mode != "ask" && ((mode != "agree" && mode != "check") || len(slots) != 1) {
		return false
	}
	for _, s := range slots {
		if s.Name != field {
			return false
		}
	}
	return true
}

func (p Analysis) conflictRequest(text []rune) DayRequest {
	r := DayRequest{contextual: true, conflict: p.Conflict}
	for i, s := range p.Actions[0].Slots {
		r.values[i] = string(text[s.Start:s.End])
		if s.Name == "minutes" {
			r.values[i] = minuteSpan(text, s)
		}
	}
	return r
}

func conflictValue(field, raw string, now time.Time) string {
	switch field {
	case "group":
		if searchtext.LooksLikeGroup(raw) && !strings.ContainsAny(raw, "\r\n\t") {
			return raw
		}
	case "minutes":
		if n, ok := durationMinutes(raw); ok {
			return strconv.Itoa(n)
		}
	case "date":
		if offset, ok := dateOffset(searchtext.Normalize(raw), now); ok {
			return now.AddDate(0, 0, offset).Format("02.01.2006")
		}
	}
	return ""
}

func (m DayMemory) prior(field string, now time.Time) string {
	switch field {
	case "date":
		return conflictValue(field, m.Date, now)
	case "group":
		return conflictValue(field, m.Group, now)
	case "minutes":
		return conflictValue(field, strconv.Itoa(m.Question.Minutes), now)
	}
	return ""
}

func (m DayMemory) evidence(text string, now time.Time) string {
	words := strings.Fields(searchtext.Normalize(text))
	var field, value string
	for i := 0; i < len(words); i++ {
		word := strings.Trim(words[i], "!?.,:;«»()")
		if word == "" {
			continue
		}
		var name, v string
		if d := conflictValue("date", word, now); d != "" && word != "сейчас" {
			name, v = "date", d
		} else if searchtext.LooksLikeGroup(word) {
			name, v = "group", word
		} else if m.Question.Minutes > 0 {
			if i+1 < len(words) {
				v = conflictValue("minutes", word+" "+strings.TrimRight(words[i+1], "!?.,:;"), now)
				if v != "" {
					i++
				}
			}
			if v == "" {
				v = conflictValue("minutes", word, now)
			}
			if v != "" {
				name = "minutes"
			}
		}
		if name == "" {
			continue
		}
		if field != "" {
			return ""
		}
		field, value = name, v
	}
	old := m.prior(field, now)
	if old == "" {
		return ""
	}
	if searchtext.TokenKey(value) == searchtext.TokenKey(old) {
		return "same_" + field
	}
	return "other_" + field
}

func (r DayRequest) resolveConflict(m DayMemory, now time.Time) (DayQuery, bool) {
	if r.conflict == "repeat" {
		return DayQuery{Pending: m.Awaiting.Field, doubt: m.Awaiting}, false
	}
	mode, field, _ := strings.Cut(r.conflict, "_")
	c := clarification{Field: field, Compared: mode != "ask"}
	a, b := r.values[0], r.values[1]
	if c.Compared {
		a, b = m.prior(field, now), a
	}
	a, b = conflictValue(field, a, now), conflictValue(field, b, now)
	if a != "" && b != "" {
		if searchtext.TokenKey(a) == searchtext.TokenKey(b) {
			req, ok := c.accept(a, now)
			if ok {
				return req.Resolve(now, m)
			}
		} else {
			c.Choices = [2]string{a, b}
		}
	}
	return DayQuery{Pending: field, doubt: c}, false
}

func (c clarification) prompt() string {
	var question, hint string
	switch c.Field {
	case "date":
		question, hint = "На какой день посмотреть расписание?", "Напишите день недели, «завтра» или дату в формате ДД.ММ.ГГГГ."
	case "minutes":
		question, hint = "Сколько минут нужно на перерыв?", "Напишите длительность, например «35 минут»."
	case "group":
		question, hint = "Для какой группы посмотреть расписание?", "Напишите номер группы."
	case "kind":
		return "Что именно вас интересует? Например, первая или последняя пара, количество занятий, окна, обед или всё расписание."
	default:
		return ClarifyDay
	}
	if c.Choices[0] == "" {
		return question + " " + hint
	}
	left, right := c.Choices[0], c.Choices[1]
	if c.Field == "minutes" {
		left += " мин"
		right += " мин"
	}
	if c.Compared {
		left += " (как раньше)"
		right += " (новое значение)"
	}
	return question + "\n1. " + left + "\n2. " + right + "\nОтветьте 1 или 2 либо укажите своё значение."
}
