package assistant

import (
	"time"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

const historyLimit = 15
const reviewPrompt = "Что уточнить в расписании? Укажите группу, день, предмет или тип вопроса. Прежний запрос сохранён."

type Topic struct {
	Group    string
	Date     string
	Question Question
	Clues    Clues `json:",omitzero"`
}

func (q Question) topic() string {
	if q.Kind == "" {
		return "day"
	}
	return q.Kind
}

type History struct {
	Last          string   `json:"last"`
	Previous      string   `json:"previous,omitempty"`
	Pending       string   `json:"pending,omitempty"`
	Selected      bool     `json:"selected,omitempty"`
	Duration      bool     `json:"duration,omitempty"`
	Topics        []string `json:"topics,omitempty"`
	Evidence      string   `json:"evidence,omitempty"`
	GroupActive   bool     `json:"group_active,omitempty"`
	SubjectActive bool     `json:"subject_active,omitempty"`
	OtherDay      bool     `json:"other_day,omitempty"`
	Changes       []int    `json:"changes,omitempty"`
	Path          []int    `json:"path,omitempty"`
}

func (m DayMemory) history(now time.Time) *History {
	if !m.active(now) {
		return nil
	}
	topics := []string{m.Question.topic()}
	changes := []int{0}
	for _, item := range m.Trail {
		if len(topics) == historyLimit {
			break
		}
		topics = append(topics, item.Question.topic())
		changes = append(changes, m.changes(item))
	}
	h := &History{Last: topics[0], Previous: m.Previous, Pending: m.Pending, Selected: m.LessonAt != "", Duration: m.Question.Minutes > 0, Topics: topics}
	h.GroupActive = m.Group != ""
	h.SubjectActive = m.Question.Subject != ""
	h.OtherDay = m.Date != now.Format(time.DateOnly)
	if len(topics) > 1 {
		h.Previous = topics[1]
		h.Changes = changes
	}
	h.Path = m.originPath()
	return h
}

const (
	groupChanged = 1 << iota
	dateChanged
	subjectChanged
)

func (m DayMemory) changes(t Topic) int {
	var mask int
	if t.Group != "" && searchtext.TokenKey(t.Group) != searchtext.TokenKey(m.Group) {
		mask |= groupChanged
	}
	if t.Date != "" && t.Date != m.Date {
		mask |= dateChanged
	}
	if t.Question.Subject != "" && searchtext.TokenKey(t.Question.Subject) != searchtext.TokenKey(m.Question.Subject) {
		mask |= subjectChanged
	}
	return mask
}

func (m DayMemory) recall(reference int, q Question) (Topic, bool) {
	if reference < 1 || reference > historyLimit || reference > len(m.Trail)+1 {
		return Topic{}, false
	}
	item := Topic{Group: m.Group, Date: m.Date, Question: m.Question}
	for i := 1; i < reference; i++ {
		if item.Question.topic() == q.topic() {
			return Topic{}, false
		}
		item = m.Trail[i-1]
	}
	return item, item.Question.topic() == q.topic() && item.Date != ""
}

func (r DayRequest) replaces(m DayMemory, now time.Time) bool {
	switch {
	case r.date != "" && r.group == "" && r.question.Minutes == 0:
		offset, ok := dateOffset(r.discard, now)
		return ok && now.AddDate(0, 0, offset).Format(time.DateOnly) == m.Date
	case r.group != "" && r.date == "" && r.question.Minutes == 0:
		return searchtext.LooksLikeGroup(r.discard) && (m.Group == "" || searchtext.TokenKey(r.discard) == searchtext.TokenKey(m.Group))
	case r.question.Minutes > 0 && r.date == "" && r.group == "":
		old, ok := durationMinutes(r.discard)
		return ok && old == m.Question.Minutes
	}
	return false
}

func (m DayMemory) extend(next DayMemory, now time.Time) DayMemory {
	if m.active(now) {
		next.Previous = m.Question.topic()
		next.Trail = append([]Topic{m.frame(0)}, m.Trail[:min(len(m.Trail), historyLimit-2)]...)
	}
	return next
}

func (m DayMemory) Continue(a Answer, group string, q Question, now time.Time) DayMemory {
	return m.extend(a.Memory(group, q, now), now)
}

func (m DayMemory) Clarify(day DayQuery, now time.Time) (DayMemory, string) {
	if day.doubt.Field != "" && m.active(now) {
		m.Awaiting, m.At = day.doubt, now
		return m, m.Awaiting.prompt()
	}
	next, prompt := day.Clarify(now)
	if next.Pending != "" {
		return m.extend(next, now), prompt
	}
	if m.active(now) {
		return m, prompt
	}
	return next, prompt
}

func (r *DayRequest) applyRelation(result Analysis, h History, m DayMemory) bool {
	r.contextual = true
	r.fullDay = result.Question == "day"
	switch result.Relation {
	case "detail":
		if !h.Selected || result.Question != h.Last || r.date != "" || r.group != "" || r.question.Minutes != 0 {
			return false
		}
		r.follow = true
		r.question = m.Question
		r.question.LessonAt = m.LessonAt
	case "recall":
		r.reference = result.Reference
		r.follow, r.ellipsis = true, true
	case "carry", "own", "repair":
		if result.Relation == "repair" && r.date == "" && r.group == "" && r.question.Minutes == 0 {
			return false
		}
		if result.Relation == "carry" && result.Question == "day" && r.date == "" && r.group == "" && r.question.Subject == "" {
			return false
		}
		if result.Question != h.Last {
			return false
		}
		r.follow, r.ellipsis = true, true
		if result.Relation == "own" {
			r.own = true
		}
	case "follow":
		r.follow = true
	case "new":
		r.follow, r.ellipsis = r.other || r.sameGroup || r.sameDate, false
	default:
		return false
	}
	return true
}
