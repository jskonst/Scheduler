package assistant

import (
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
)

type Answer struct {
	Date     time.Time
	Text     string
	Pending  string
	LessonAt string
}

func (a Answer) Memory(group string, q Question, now time.Time) DayMemory {
	m := RememberDay(group, a.Date, now)
	if q.Kind == "lunch" || q.Kind == "gaps" {
		q.Subject = ""
	}
	q.LookAhead = false
	q.LessonAt = ""
	m.Question = q
	m.LessonAt = a.LessonAt
	m.Pending = a.Pending
	return m
}

type interval struct {
	start, end int
}

type class struct {
	interval
	lesson domain.Lesson
}

func (q Question) Until(date time.Time) time.Time {
	if q.Kind == "next" && q.LookAhead {
		return date.AddDate(0, 0, 6)
	}
	return date
}

func (q Question) Answer(days map[time.Time][]domain.Lesson, date, now time.Time, teaching bool) Answer {
	if q.Kind == "lunch" || q.Kind == "gaps" {
		q.Subject = ""
	}
	today := helpers.NormalizeDate(now)
	until := q.Until(date)
	for d := date; !d.After(until); d = d.AddDate(0, 0, 1) {
		key := helpers.NormalizeDate(d)
		at := -1
		if key.Equal(today) {
			at = now.Hour()*60 + now.Minute()
		}
		classes, valid := scheduledClasses(days[key], q)
		if !valid {
			return Answer{Date: d, Text: "В расписании есть занятие без точного времени. Проверьте расписание на день."}
		}
		if q.LessonAt != "" {
			answer := describe("Занятие в "+q.LessonAt, classes, teaching, func(c class) bool { return clock(c.start) == q.LessonAt })
			if answer.Text == "" {
				answer.Text = "В этом слоте занятия больше нет. Проверьте расписание на день."
			}
			answer.Date = d
			return answer
		}
		if q.Kind == "next" {
			for _, c := range classes {
				if c.start > at {
					heading := "Следующая пара"
					if at >= 0 {
						heading += fmt.Sprintf(" через %d мин", c.start-at)
					}
					answer := describe(heading, classes, teaching, func(item class) bool { return item.start == c.start })
					answer.Date = d
					return answer
				}
			}
			continue
		}
		if len(classes) == 0 {
			if q.Catalog && q.Subject != "" {
				return Answer{Date: d, Text: "На выбранный день занятий по дисциплине «" + q.Subject + "» нет."}
			}
			if q.Subject != "" {
				return Answer{Date: d, Text: "Не нашёл этот предмет в расписании на выбранный день. Проверьте название или откройте весь день."}
			}
			return Answer{Date: d, Text: "На этот день занятий нет."}
		}
		answer := q.onDay(classes, at, teaching)
		answer.Date = d
		return answer
	}
	if q.LookAhead {
		return Answer{Date: date, Text: "В расписании на ближайшие семь дней больше нет занятий по этому запросу."}
	}
	return Answer{Date: date, Text: "На выбранный день больше нет занятий по этому запросу."}
}

func scheduledClasses(lessons []domain.Lesson, q Question) ([]class, bool) {
	classes := make([]class, 0, len(lessons))
	for _, lesson := range lessons {
		if !q.MatchesSubject(lesson.Subject) {
			continue
		}
		start, ok := clockMinute(lesson.TimeStart)
		end, valid := clockMinute(lesson.TimeEnd)
		if !ok || !valid || end <= start {
			return nil, false
		}
		classes = append(classes, class{interval{start, end}, lesson})
	}
	slices.SortStableFunc(classes, func(a, b class) int { return a.start - b.start })
	return classes, true
}

func clockMinute(value string) (int, bool) {
	value = strings.TrimSpace(value)
	if len(value) == 8 && strings.HasSuffix(value, ":00") {
		value = value[:5]
	}
	t, err := time.Parse("15:04", value)
	return t.Hour()*60 + t.Minute(), err == nil
}

func clock(min int) string {
	return fmt.Sprintf("%02d:%02d", min/60, min%60)
}

func (q Question) onDay(classes []class, at int, teaching bool) Answer {
	first, last := classes[0].start, classes[0].end
	slots := map[interval]bool{}
	for _, c := range classes {
		last = max(last, c.end)
		slots[c.interval] = true
	}
	var text string
	switch q.Kind {
	case "count":
		text = fmt.Sprintf("Всего пар — %d.", len(slots))
		if len(slots) < len(classes) {
			text += " Параллельные занятия с одинаковым временем посчитал один раз."
		}
	case "first":
		return describe("Первая пара", classes, teaching, func(c class) bool { return c.start == first })
	case "last":
		return describe("Последняя пара", classes, teaching, func(c class) bool { return c.end == last })
	case "span":
		text = fmt.Sprintf("Начало занятий в %s, конец в %s.", clock(first), clock(last))
	case "current":
		answer := describe("Сейчас идёт", classes, teaching, func(c class) bool { return c.start <= at && at < c.end })
		if answer.Text != "" {
			return answer
		}
		text = "Сейчас занятий нет."
		for _, c := range classes {
			if c.start > at {
				text += " Ближайшая пара в " + clock(c.start) + "."
				break
			}
		}
	case "lunch", "gaps":
		return q.breaks(classes, at)
	default:
		return describe("Занятия по предмету", classes, teaching, func(class) bool { return true })
	}
	return Answer{Text: text}
}

func describe(heading string, classes []class, teaching bool, include func(class) bool) Answer {
	var start string
	var lines []string
	for _, c := range classes {
		if !include(c) {
			continue
		}
		if len(lines) == 0 {
			start = clock(c.start)
		} else if start != clock(c.start) {
			start = ""
		}
		if len(lines) == 5 {
			start = ""
			lines = append(lines, "Остальные занятия — в расписании на день.")
			break
		}
		lesson := c.lesson
		who := lesson.Teacher
		if teaching {
			who = lesson.GroupName
		}
		line := clock(c.start) + "–" + clock(c.end)
		for _, field := range []string{lesson.Subject, lesson.Room, who} {
			field = strings.TrimSpace(field)
			if field != "" {
				if chars := []rune(field); len(chars) > 100 {
					field = string(chars[:99]) + "…"
				}
				line += " · " + field
			}
		}
		if lesson.Subgroup > 0 {
			line += fmt.Sprintf(" · подгруппа %d", lesson.Subgroup)
		}
		lines = append(lines, line)
	}
	if len(lines) == 0 {
		return Answer{}
	}
	return Answer{Text: heading + "\n" + strings.Join(lines, "\n"), LessonAt: start}
}
