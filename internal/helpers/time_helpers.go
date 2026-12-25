package helpers

import (
	"fmt"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
)

func ParseCalendarDate(value string, location *time.Location) (time.Time, error) {
	for _, layout := range []string{"02.01.2006", "2006-01-02", "02.01.06"} {
		date, err := time.ParseInLocation(layout, value, location)
		if err == nil {
			if date.Year() < 2000 || date.Year() > 2100 {
				return time.Time{}, fmt.Errorf("year is out of range")
			}
			return date, nil
		}
	}
	return time.Time{}, fmt.Errorf("unsupported date %q", value)
}

func NormalizeDate(t time.Time) time.Time {
	return time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
}

func Weekday(t time.Time) int {
	d := int(t.Weekday())
	if d == 0 {
		return 7
	}
	return d
}

func DetermineWeekType(date, semesterStart time.Time) domain.WeekType {
	date = NormalizeDate(date)
	semesterStart = NormalizeDate(semesterStart)
	daysDiff := int(date.Sub(semesterStart).Hours() / 24)
	if daysDiff < 0 {
		daysDiff = 0
	}
	weekNumber := daysDiff/7 + 1
	if weekNumber%2 == 1 {
		return domain.WeekTypeOdd
	}
	return domain.WeekTypeEven
}

func MatchesWeekType(lessonWeekType, currentWeekType domain.WeekType) bool {
	if lessonWeekType == domain.WeekTypeEvery {
		return true
	}
	return lessonWeekType == currentWeekType
}
