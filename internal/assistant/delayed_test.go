package assistant

import (
	"strconv"
	"strings"
	"testing"
	"time"
)

func delayedMemory(t *testing.T, want DayQuery, tag string, now time.Time) DayMemory {
	t.Helper()
	parts := strings.Split(tag, ".")
	if len(parts) != 3 {
		t.Fatal(tag)
	}
	field, source := parts[0], parts[1]
	delay, err := strconv.Atoi(parts[2])
	if err != nil || delay < 2 || delay > 10 {
		t.Fatal(tag)
	}
	date := now.AddDate(0, 0, want.Offset)
	m := injectedMemory(t, want, field, now)
	original := Topic{Group: want.Group, Date: date.Format(time.DateOnly), Question: want.Question}
	correct := original.values()
	m.Trail[1].Clues = m.Trail[1].values()
	if source == "before" {
		m.Trail[0] = original
	}
	m.Trail[0].Clues = m.Trail[0].values()
	switch source {
	case "hint":
		m.Clues = correct
	case "explicit":
		m.Clues = m.frame(0).values()
	case "before":
	default:
		t.Fatal(source)
	}
	for i := 0; i < delay; i++ {
		group, q := m.Group, m.Question
		next, parseErr := time.Parse(time.DateOnly, m.Date)
		if parseErr != nil {
			t.Fatal(parseErr)
		}
		if field != "topic" {
			q.Kind = []string{"day", "first", "last", "count"}[i%4]
			if q.Kind == "day" {
				q.Kind = ""
			}
		}
		if field != "date" {
			next = now.AddDate(0, 0, (i+2)%6)
		}
		if field != "group" && i%2 == 0 {
			group = "2/726"
		}
		if i == delay-1 {
			if field != "topic" {
				q.Kind = want.Question.Kind
			}
			if field != "group" {
				group = want.Group
			}
			if field != "date" {
				next = date
			}
		}
		m = m.Continue(Answer{Date: next}, group, q, now)
		if field != "date" {
			m.Clues.Date = m.Date
		}
		if field != "topic" {
			m.Clues.Topic = q.topic()
		}
		if field != "group" {
			m.Clues.Group = group
		}
	}
	return m
}
