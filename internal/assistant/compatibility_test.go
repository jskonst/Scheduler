package assistant

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
)

func TestRecordedDecisions(t *testing.T) {
	path := os.Getenv("SCHEDULER_AI_RECORDED")
	if path == "" {
		t.Skip("requires recorded dialogue results")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var suites map[string]json.RawMessage
	if err = json.Unmarshal(data, &suites); err != nil {
		t.Fatal(err)
	}
	count := 0
	for name, raw := range suites {
		if name == "version" || strings.Contains(name, "_") {
			continue
		}
		var report dialogueReport
		if err = json.Unmarshal(raw, &report); err != nil {
			t.Fatal(err)
		}
		for i, r := range report.Turns {
			var a Analysis
			if r.Network != nil {
				a = *r.Network
			}
			now := dialogueClock()
			req, ok := r.Before.FollowUp(r.Text, now)
			if !ok {
				req, ok = r.Before.Parse(t.Context(), stubParser{a}, r.Text, now)
			}
			q, valid := req.Resolve(now, r.Before)
			if (ok && valid) != r.Resolved || q.Group != r.Got.Group || q.Offset != r.Got.Offset || q.Question != r.Got.Question || q.Pending != r.Got.Pending {
				t.Errorf("%s %d %q %s %s got %+v want %+v", name, i, r.Text, a.Relation, a.Question, q, r.Got)
			}
			count++
		}
	}
	if count == 0 {
		t.Fatal("empty report")
	}
	t.Logf("checked %d turns", count)
}
