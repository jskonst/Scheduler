package assistant

import (
	"fmt"
	"strings"
)

func (i interval) length() int { return i.end - i.start }

func (i interval) String() string {
	return fmt.Sprintf("%s–%s (%d мин)", clock(i.start), clock(i.end), i.length())
}

func (q Question) breaks(classes []class, at int) Answer {
	end := classes[0].end
	var gaps []interval
	var longest interval
	for _, c := range classes[1:] {
		start := end
		if q.Kind == "lunch" || q.Minutes > 0 {
			start = max(at, start)
		}
		if c.start > start {
			gap := interval{start, c.start}
			gaps = append(gaps, gap)
			if gap.length() > longest.length() {
				longest = gap
			}
		}
		end = max(end, c.end)
	}
	if len(gaps) == 0 {
		return Answer{Text: "Свободного времени между занятиями нет."}
	}
	if q.Minutes > 0 {
		if longest.length() < q.Minutes {
			return Answer{Text: fmt.Sprintf("На %d мин времени не хватит. Самый длинный перерыв — %s.", q.Minutes, longest)}
		}
		for _, gap := range gaps {
			if gap.length() >= q.Minutes {
				return Answer{Text: fmt.Sprintf("Да, на %d мин хватит времени. Подойдёт перерыв %s.", q.Minutes, gap)}
			}
		}
	}
	lines := []string{"Перерывы между занятиями"}
	for i, gap := range gaps {
		if i == 12 {
			lines = append(lines, "Остальные перерывы — в расписании на день.")
			break
		}
		lines = append(lines, gap.String())
	}
	if len(gaps) > 1 {
		lines = append(lines, "Самый длинный перерыв — "+longest.String()+".")
	}
	if q.Kind == "lunch" {
		lines = append(lines, "Сколько минут вам нужно на обед?")
		return Answer{Text: strings.Join(lines, "\n"), Pending: "minutes"}
	}
	return Answer{Text: strings.Join(lines, "\n")}
}
