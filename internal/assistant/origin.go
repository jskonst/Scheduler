package assistant

import (
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type Origin struct {
	Field  string `json:"field"`
	Step   int    `json:"step"`
	Source string `json:"source"`
}

type Clues struct {
	Group   string `json:",omitempty"`
	Date    string `json:",omitempty"`
	Subject string `json:",omitempty"`
	Topic   string `json:",omitempty"`
}

var originBits = map[string]int{"group": 1, "date": 2, "subject": 4, "topic": 8}

func (m DayMemory) delayedCorrection(text string) bool {
	key := " " + searchtext.TokenKey(text) + " "
	return len(m.Trail) > 0 && contains(key, " ты ", " выше ", " назад ", " в начале ", " с начала ", " тогда ", " раньше ") && m.originPath() != nil
}

func (m DayMemory) frame(index int) Topic {
	if index == 0 {
		return Topic{Group: m.Group, Date: m.Date, Question: m.Question, Clues: m.Clues}
	}
	return m.Trail[index-1]
}

func (t Topic) values() Clues {
	return Clues{Group: t.Group, Date: t.Date, Subject: t.Question.Subject, Topic: t.Question.topic()}
}

func (c Clues) get(field string) string {
	switch field {
	case "group":
		return c.Group
	case "date":
		return c.Date
	case "subject":
		return c.Subject
	case "topic":
		return c.Topic
	}
	return ""
}

func (m DayMemory) originPath() []int {
	n := min(len(m.Trail)+1, historyLimit)
	path := make([]int, n)
	noted := false
	for i := range n {
		frame := m.frame(i)
		for field, bit := range originBits {
			value := searchtext.TokenKey(frame.values().get(field))
			if i+1 < n && searchtext.TokenKey(m.frame(i+1).values().get(field)) != value {
				path[i] |= bit
			}
			if clue := frame.Clues.get(field); clue != "" {
				noted = true
				path[i] |= bit << 4
				if searchtext.TokenKey(clue) != value {
					path[i] |= bit << 8
				}
			}
		}
	}
	if !noted {
		return nil
	}
	return path
}

func (m DayMemory) Observe(text string, now time.Time) DayMemory {
	key := " " + searchtext.TokenKey(text) + " "
	if contains(key, " или ", " либо ", " не ", " вместо ", " следующий ", " следующую ", " прошлую ", " прошлый ", " позже ", " верни ", " назад ", " откати ", " обратно ", " предыдущ", " прежн", " возвращ") {
		return m
	}
	if groups := groupPattern.FindAllStringSubmatch(text, 2); len(groups) == 1 && searchtext.LooksLikeGroup(groups[0][1]) && !contains(key, " аудитор", " кабинет", " корпу") {
		m.Clues.Group = groups[0][1]
	}
	var dates []string
	previous := ""
	for _, word := range strings.Fields(searchtext.Normalize(text)) {
		w := strings.Trim(word, "!?.,:;«»()")
		if _, weekdayName := weekday[w]; weekdayName && (previous == "этот" || previous == "эту" || previous == "это") {
			w = previous + " " + w
		}
		if d, ok := dateOffset(w, now); ok && w != "сейчас" {
			dates = append(dates, now.AddDate(0, 0, d).Format(time.DateOnly))
		}
		previous = w
	}
	if len(dates) == 1 {
		m.Clues.Date = dates[0]
	}
	m.Clues.Topic = explicitTopic(key)
	if m.Clues.Topic == "" {
		switch {
		case contains(key, " сколько пар ", " сколько заняти", " сколько лекци", " посчитай "):
			m.Clues.Topic = "count"
		case contains(key, " заканчива", " последняя ", " когда домой ", " освобожда"):
			m.Clues.Topic = "last"
		case contains(key, " первая ", " на первую ", " во сколько начало "):
			m.Clues.Topic = "first"
		case contains(key, " все пары ", " весь список ", " все занятия "):
			m.Clues.Topic = "day"
		}
	}
	if !m.Question.Catalog && strings.Count(key, " по ") == 1 {
		_, tail, _ := strings.Cut(key, " по ")
		for _, subject := range subjectHints {
			if strings.HasPrefix(tail, subject+" ") {
				m.Clues.Subject = subject
				full := searchtext.TokenKey(m.Question.Subject)
				if strings.HasPrefix(full, subject+" ") && strings.HasPrefix(tail, full+" ") {
					m.Clues.Subject = full
				}
				break
			}
		}
	}
	return m
}

var subjectHints = []string{
	"истории россии", "базам данных", "английскому языку", "иностранному языку", "высшей математике",
	"теории вероятностей", "начертательной геометрии", "анализу данных", "операционным системам",
	"дискретной математике", "инженерной графике", "линейной алгебре", "компьютерным сетям",
	"истории", "физике", "химии", "алгебре", "геометрии", "английскому", "математике", "информатике",
	"программированию", "экономике", "биологии", "философии", "статистике", "сопромату", "физкультуре",
	"матану", "физре", "теормеху", "бжд", "электротехнике", "механике", "вышке", "терверу", "линалу",
}

func (p Analysis) validOrigin() bool {
	o := p.Origin
	if originBits[o.Field] == 0 || o.Step < 1 || o.Step > historyLimit || p.Confidence < .8 || p.Question != "" || p.Relation != "" ||
		p.Conflict != "" || p.Review != "" || p.Tracking != nil || len(p.Actions) != 1 || p.Actions[0].Intent != "schedule" {
		return false
	}
	slots := p.Actions[0].Slots
	switch o.Source {
	case "hint", "before":
		return len(slots) == 0
	case "explicit":
		return o.Field != "topic" && len(slots) == 1 && slots[0].Name == o.Field
	}
	return false
}

func (p Analysis) originRequest(text []rune) DayRequest {
	r := DayRequest{origin: p.Origin}
	if p.Origin.Source == "explicit" {
		slot := p.Actions[0].Slots[0]
		r.values[0] = string(text[slot.Start:slot.End])
	}
	return r
}

func (o Origin) allowed(m DayMemory) bool {
	path := m.originPath()
	bit := originBits[o.Field]
	if bit == 0 || o.Step < 1 || o.Step > len(path) {
		return false
	}
	for _, v := range path[:o.Step-1] {
		if v&(bit|bit<<4) != 0 {
			return false
		}
	}
	v := path[o.Step-1]
	switch o.Source {
	case "hint":
		return v&(bit<<8) != 0
	case "before":
		return o.Step < len(path) && v&bit != 0 && v&(bit<<4) == 0
	case "explicit":
		return v&(bit|bit<<4) != 0 || o.Step == len(path)
	}
	return false
}

func (r DayRequest) resolveOrigin(m DayMemory, now time.Time) (DayQuery, bool) {
	o := *r.origin
	ask := DayQuery{Pending: "review"}
	if !m.active(now) || m.Pending != "" || m.Awaiting.Field != "" || !o.allowed(m) || m.Question.Kind == "current" || m.Question.Kind == "next" {
		return ask, false
	}
	value := r.values[0]
	switch o.Source {
	case "hint":
		value = m.frame(o.Step - 1).Clues.get(o.Field)
	case "before":
		value = m.frame(o.Step).values().get(o.Field)
	}
	if value == "" || len([]rune(value)) > 100 {
		return ask, false
	}
	group, date, q := m.Group, m.Date, m.Question
	switch o.Field {
	case "group":
		if !searchtext.LooksLikeGroup(value) {
			return ask, false
		}
		group = value
	case "date":
		date = searchtext.Normalize(value)
	case "subject":
		if q.Kind == "gaps" || q.Kind == "lunch" {
			return ask, false
		}
		q.Subject = value
		q.Catalog = o.Source == "before" && m.frame(o.Step).Question.Catalog
	case "topic":
		switch value {
		case "day":
			q = Question{}
		case "count", "first", "last", "span":
			q = Question{Kind: value, Subject: q.Subject}
		case "gaps", "lunch":
			q = Question{Kind: value}
		default:
			return ask, false
		}
	}
	offset, ok := dateOffset(date, now)
	if !ok {
		return ask, false
	}
	q.LookAhead = false
	q.LessonAt = ""
	return DayQuery{Group: group, Offset: offset, Question: q, patch: o}, true
}

func (m DayMemory) Repaired(q DayQuery, now time.Time) DayMemory {
	o := q.patch
	if o.Step == 0 || !m.active(now) || !o.allowed(m) {
		return m
	}
	m.Trail = append([]Topic(nil), m.Trail...)
	for i := 0; i < o.Step; i++ {
		t := m.frame(i)
		switch o.Field {
		case "group":
			t.Group, t.Clues.Group = q.Group, ""
		case "date":
			t.Date, t.Clues.Date = now.AddDate(0, 0, q.Offset).Format(time.DateOnly), ""
		case "subject":
			if t.Question.Kind != "gaps" && t.Question.Kind != "lunch" {
				t.Question.Subject = q.Question.Subject
				t.Question.Catalog = q.Question.Catalog
			}
			t.Clues.Subject = ""
		case "topic":
			t.Question.Kind, t.Question.Minutes = q.Question.Kind, q.Question.Minutes
			if q.Question.Kind == "lunch" || q.Question.Kind == "gaps" {
				t.Question.Subject = ""
			}
			t.Clues.Topic = ""
		}
		if i == 0 {
			m.Group, m.Date, m.Question, m.Clues = t.Group, t.Date, t.Question, t.Clues
			m.LessonAt = ""
		} else {
			m.Trail[i-1] = t
		}
	}
	if len(m.Trail) > 0 {
		m.Previous = m.Trail[0].Question.topic()
	}
	return m
}
