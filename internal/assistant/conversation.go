package assistant

import (
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/helpers"
)

const conversationTTL = 30 * time.Minute
const ClarifyDay = "Уточните группу и день. Например, «покажи 4/148 на завтра» или «мои пары в пятницу»."

type DayMemory struct {
	AwaitSubject bool `json:",omitempty"`
	Group        string
	Date         string
	At           time.Time
	Question     Question      `json:",omitzero"`
	Pending      string        `json:",omitempty"`
	LessonAt     string        `json:",omitempty"`
	Previous     string        `json:",omitempty"`
	Trail        []Topic       `json:",omitempty"`
	Awaiting     clarification `json:",omitzero"`
	Clues        Clues         `json:",omitzero"`
}

func RememberDay(group string, date, now time.Time) DayMemory {
	return DayMemory{Group: group, Date: date.Format(time.DateOnly), At: now}
}

var weekday = map[string]time.Weekday{
	"понедельник": time.Monday, "пн": time.Monday,
	"вторник": time.Tuesday, "вт": time.Tuesday,
	"среда": time.Wednesday, "среду": time.Wednesday, "ср": time.Wednesday,
	"четверг": time.Thursday, "чт": time.Thursday,
	"пятница": time.Friday, "пятницу": time.Friday, "пт": time.Friday,
	"суббота": time.Saturday, "субботу": time.Saturday, "сб": time.Saturday,
	"воскресенье": time.Sunday, "вс": time.Sunday,
	"понедельника": time.Monday, "вторника": time.Tuesday, "среды": time.Wednesday, "четверга": time.Thursday,
	"пятницы": time.Friday, "субботы": time.Saturday, "воскресенья": time.Sunday,
	"понедельнику": time.Monday, "вторнику": time.Tuesday, "среде": time.Wednesday, "четвергу": time.Thursday,
	"пятнице": time.Friday, "субботе": time.Saturday, "воскресенью": time.Sunday,
}

func (m DayMemory) active(now time.Time) bool {
	age := now.Sub(m.At)
	return !m.At.IsZero() && age >= 0 && age < conversationTTL && m.Date != ""
}

func (r DayRequest) Resolve(now time.Time, memory DayMemory) (DayQuery, bool) {
	if r.origin != nil {
		return r.resolveOrigin(memory, now)
	}
	if r.reviewPending {
		return DayQuery{Pending: "review", subjectChoice: r.subjectChoice}, false
	}
	if r.ambiguous {
		return DayQuery{}, false
	}
	active := memory.active(now)
	if r.contextual && !active {
		return DayQuery{}, false
	}
	if r.tracking != nil {
		if r.audit != nil {
			return r.resolveAudit(now, memory)
		}
		return r.resolveTracking(now, memory)
	}
	if r.conflict != "" {
		return r.resolveConflict(memory, now)
	}
	if r.reference != 0 {
		topic, ok := memory.recall(r.reference, r.question)
		if !ok {
			return DayQuery{}, false
		}
		memory.Group, memory.Date, memory.Question = topic.Group, topic.Date, topic.Question
	}
	if r.discard != "" && !r.replaces(memory, now) {
		return DayQuery{}, false
	}
	if r.other && (!active || memory.Group == "") || r.sameDate && !active {
		return DayQuery{}, false
	}
	day := DayQuery{Group: r.group, Question: r.question}
	if active && r.follow {
		if day.Group == "" && !r.own {
			day.Group = memory.Group
		}
		if r.ellipsis {
			day.Question = memory.Question
			day.Question.LookAhead = false
			if r.question.Minutes != 0 {
				day.Question.Minutes = r.question.Minutes
			}
		}
	}
	live := day.Question.LessonAt == "" && (day.Question.Kind == "next" || day.Question.Kind == "current")
	if r.date != "" {
		offset, ok := dateOffset(r.date, now)
		if !ok {
			if day.Question.Specific() && !r.askKind && !live {
				day.Pending = "date"
				return day, false
			}
			return DayQuery{}, false
		}
		day.Offset = offset
	} else if active && r.follow && (!live || r.ellipsis || r.sameDate) {
		then, err := time.Parse(time.DateOnly, memory.Date)
		if err != nil {
			return DayQuery{}, false
		}
		day.Offset = int(then.Sub(helpers.NormalizeDate(now)) / (24 * time.Hour))
	} else if day.Group == "" && !r.fullDay && !day.Question.Specific() && !r.askKind {
		return DayQuery{}, false
	}
	if r.askKind || live && (day.Offset < 0 || day.Question.Kind == "current" && day.Offset != 0) {
		day.Pending = "kind"
		day.Question = Question{}
		return day, false
	}
	day.Question.LookAhead = live && day.Question.Kind == "next" && day.Offset == 0 && r.date == "" && !r.sameDate && !r.ellipsis
	return day, true
}

func dateOffset(value string, now time.Time) (int, bool) {
	date := strings.TrimPrefix(strings.TrimPrefix(value, "на "), "за ")
	switch date {
	case "сегодня", "сейчас", "сегодняшний", "сегодняшнее", "сегодняшнюю", "сегодняшнего":
		return 0, true
	case "завтра", "завтрашний", "завтрашнее", "завтрашнюю", "завтрашнего":
		return 1, true
	case "послезавтра", "через два дня", "через 2 дня":
		return 2, true
	case "вчера":
		return -1, true
	}
	date = strings.TrimPrefix(strings.TrimPrefix(strings.TrimPrefix(date, "в "), "во "), "для ")
	date = strings.TrimPrefix(date, "по ")
	if now.IsZero() {
		return 0, false
	}
	if w, ok := weekday[date]; ok {
		return (int(w) - int(now.Weekday()) + 7) % 7, true
	}
	if fixed, err := helpers.ParseCalendarDate(date, time.UTC); err == nil {
		return int(fixed.Sub(helpers.NormalizeDate(now)) / (24 * time.Hour)), true
	}
	prefix, word, _ := strings.Cut(date, " ")
	w, ok := weekday[word]
	if !ok {
		return 0, false
	}
	offset := (int(w)+6)%7 - (int(now.Weekday())+6)%7
	switch prefix {
	case "этот", "эту", "это":
		return offset, true
	case "следующий", "следующую", "следующее":
		return offset + 7, true
	case "прошлый", "прошлую", "прошлое":
		return offset - 7, true
	}
	return 0, false
}
