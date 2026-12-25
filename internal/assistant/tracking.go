package assistant

import (
	"time"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type Tracking struct {
	Group   string `json:"group"`
	Date    string `json:"date"`
	Subject string `json:"subject"`
}

func (p Analysis) validTracking() bool {
	if p.Question == "" || p.Confidence < minConfidence || !p.clearQuestion() || p.Conflict != "" ||
		(p.Relation != "" && p.Relation != "follow" && p.Relation != "carry") {
		return false
	}
	if p.Actions[0].Intent != "schedule" && p.Actions[0].Intent != "next_lesson" {
		return false
	}
	t := p.Tracking
	if p.Reference != 0 {
		if p.Reference < 2 || p.Relation == "" {
			return false
		}
		if !t.partial() {
			if p.Relation != "carry" || len(p.Actions[0].Slots) != 0 || t.Group != "keep" {
				return false
			}
			if t.Date != "keep" && p.Question != "current" && p.Question != "next" ||
				t.Subject != "keep" && p.Question != "gaps" && p.Question != "lunch" {
				return false
			}
		}
	}
	if p.Relation == "" && t.needsHistory() {
		return false
	}
	if (p.Question == "gaps" || p.Question == "lunch") && t.Subject != "reset" {
		return false
	}
	if (p.Question == "current" || p.Question == "next") && t.Date != "reset" {
		return false
	}
	expected := map[string]string{"group": t.Group, "date": t.Date, "subject": t.Subject}
	for _, slot := range p.Actions[0].Slots {
		if expected[slot.Name] != "set" && !(expected[slot.Name] == "before" && slot.Name != "subject" && p.Relation == "carry") {
			return false
		}
		delete(expected, slot.Name)
	}
	for _, source := range expected {
		if source != "reset" && source != "keep" && !fromHistory(source) {
			return false
		}
	}
	return true
}

func fromHistory(source string) bool {
	return source == "back" || source == "initial"
}

func (t Tracking) partial() bool {
	return fromHistory(t.Group) || fromHistory(t.Date) || fromHistory(t.Subject)
}

func (t Tracking) needsHistory() bool {
	for _, v := range []string{t.Group, t.Date, t.Subject} {
		if v == "keep" || v == "before" || fromHistory(v) {
			return true
		}
	}
	return false
}

func (m DayMemory) historicalValue(field string, initial bool) string {
	n := min(len(m.Trail), historyLimit-1)
	for i := range n {
		idx := i
		if initial {
			idx = n - 1 - i
		}
		item := m.Trail[idx]
		switch field {
		case "group":
			if item.Group != "" && (initial || searchtext.TokenKey(item.Group) != searchtext.TokenKey(m.Group)) {
				return item.Group
			}
		case "date":
			if item.Date != "" && (initial || item.Date != m.Date) {
				return item.Date
			}
		case "subject":
			if item.Question.Subject != "" && (initial || searchtext.TokenKey(item.Question.Subject) != searchtext.TokenKey(m.Question.Subject)) {
				return item.Question.Subject
			}
		}
	}
	return ""
}

func (r DayRequest) resolveTracking(now time.Time, m DayMemory) (DayQuery, bool) {
	t := r.tracking
	if (t.needsHistory() || r.ellipsis) && !m.active(now) {
		return DayQuery{}, false
	}
	if r.reference != 0 {
		if !m.active(now) || r.reference < 2 || r.reference > historyLimit || r.reference > len(m.Trail)+1 {
			return DayQuery{Pending: "history"}, false
		}
		item := m.Trail[r.reference-2]
		if item.Date == "" {
			return DayQuery{Pending: "history"}, false
		}
		if t.partial() {
			m.Trail = []Topic{item}
		} else {
			if item.Question.topic() != r.question.topic() {
				return DayQuery{Pending: "history"}, false
			}
			m.Group, m.Date, m.Question = item.Group, item.Date, item.Question
		}
	}
	selectValue := func(source, field, fresh, last string) string {
		switch source {
		case "set":
			return fresh
		case "keep":
			return last
		case "before", "back", "initial":
			return m.historicalValue(field, source == "initial")
		}
		return ""
	}
	if t.Group == "before" && searchtext.TokenKey(r.group) != searchtext.TokenKey(m.Group) {
		return DayQuery{Pending: "history"}, false
	}
	if t.Date == "before" {
		offset, ok := dateOffset(r.date, now)
		if !ok || now.AddDate(0, 0, offset).Format(time.DateOnly) != m.Date {
			return DayQuery{Pending: "history"}, false
		}
	}
	group := selectValue(t.Group, "group", r.group, m.Group)
	date := selectValue(t.Date, "date", r.date, m.Date)
	subject := selectValue(t.Subject, "subject", r.question.Subject, m.Question.Subject)
	if ((fromHistory(t.Group) || t.Group == "before") && group == "") || ((fromHistory(t.Date) || t.Date == "before") && date == "") ||
		(fromHistory(t.Subject) && subject == "") {
		return DayQuery{Pending: "history"}, false
	}
	q := r.question
	if r.topicReference != 0 {
		if !m.active(now) || r.topicReference < 2 || r.topicReference > min(historyLimit, len(m.Trail)+1) {
			return DayQuery{Pending: "history"}, false
		}
		prior := m.Trail[r.topicReference-2].Question
		if prior.topic() != q.topic() {
			return DayQuery{Pending: "history"}, false
		}
		q.Minutes = prior.Minutes
	}
	if r.ellipsis {
		q = m.Question
		q.LessonAt = ""
	}
	q.Subject = subject
	q.Catalog = t.Subject == "keep" && m.Question.Catalog && subject != ""
	if (fromHistory(t.Subject) || t.Subject == "before") && subject != "" {
		for _, item := range m.Trail {
			if item.Question.Subject == subject && item.Question.Catalog {
				q.Catalog = true
				break
			}
		}
	}
	q.LookAhead = q.Kind == "next" && t.Date == "reset"
	result := DayQuery{Group: group, Question: q}
	if date != "" {
		offset, ok := dateOffset(date, now)
		if !ok {
			result.Pending = "date"
			return result, false
		}
		result.Offset = offset
	}
	return result, true
}
