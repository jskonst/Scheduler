package assistant

import (
	"testing"
	"time"
)

func injectedMemory(t *testing.T, want DayQuery, field string, now time.Time) DayMemory {
	t.Helper()
	prior := want
	switch field {
	case "subject":
		prior.Question.Subject = "политологии"
	case "date":
		prior.Offset = (want.Offset + 3) % 7
	case "group":
		prior.Group = "6/902"
	case "topic":
		prior.Question.Kind = "last"
		if want.Question.Kind == "last" {
			prior.Question.Kind = "first"
		}
	default:
		t.Fatalf("unknown injection %s", field)
	}
	if prior == want {
		t.Fatal("missing error")
	}
	m := Answer{Date: now.AddDate(0, 0, 1)}.Memory("5/406", Question{Kind: "count", Subject: "физике"}, now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 5)}, "5/460", Question{Kind: "first"}, now)
	return m.Continue(Answer{Date: now.AddDate(0, 0, prior.Offset)}, prior.Group, prior.Question, now)
}
