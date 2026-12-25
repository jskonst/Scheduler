package assistant

import (
	"context"
	"encoding/csv"
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
)

type dialogueResult struct {
	Case, Text, Tag string
	Before          DayMemory
	Want, Got       DayQuery
	Resolved, Match bool
	Answer          string
	Network         *Analysis
}

type dialogueReport struct {
	Chains, Complete, Correct int
	Turns                     []dialogueResult
}

type recordingParser struct {
	Parser
	t       *testing.T
	version string
	result  *Analysis
}

func (p *recordingParser) Parse(ctx context.Context, req Request) (Analysis, error) {
	a, err := p.Parser.Parse(ctx, req)
	if err != nil || a.Version != p.version {
		p.t.Fatalf("model failed on %q: %v", req.Text, err)
	}
	p.result = &a
	return a, nil
}

func dialogueClock() time.Time {
	return time.Date(2026, 12, 21, 10, 5, 0, 0, time.FixedZone("MSK", 3*3600))
}

func parseTurn(t *testing.T, parser Parser, version string, m DayMemory, id, text string, want DayQuery, now time.Time) dialogueResult {
	probe := &recordingParser{Parser: parser, t: t, version: version}
	req, ok := m.FollowUp(text, now)
	if !ok {
		req, ok = m.Parse(t.Context(), probe, text, now)
	}
	q, resolved := req.Resolve(now, m)
	row := dialogueResult{Case: id, Text: text, Before: m, Want: want, Got: q, Resolved: ok && resolved, Network: probe.result}
	row.Match = row.matches()
	return row
}

func dialogueLessons(now time.Time) map[time.Time][]domain.Lesson {
	days := map[time.Time][]domain.Lesson{}
	for i := 0; i < 14; i++ {
		days[helpers.NormalizeDate(now.AddDate(0, 0, i))] = []domain.Lesson{
			{Subject: "Геометрия", Room: "200", Teacher: "Петров", TimeStart: "08:00", TimeEnd: "09:30"},
			{Subject: "Физика", Room: "213", Teacher: "Сидоров", TimeStart: "09:55", TimeEnd: "11:25"},
			{Subject: "Алгебра", Room: "101", Teacher: "Иванов", TimeStart: "12:05", TimeEnd: "13:35"},
		}
	}
	return days
}

func (row dialogueResult) advance(days map[time.Time][]domain.Lesson, now time.Time) (DayMemory, string) {
	q := row.Got
	if !row.Resolved {
		return row.Before.Clarify(q, now)
	}
	date := now.AddDate(0, 0, q.Offset)
	a := Answer{Date: date}
	if q.Question.Specific() {
		a = q.Question.Answer(days, date, now, false)
	}
	return row.Before.Repaired(q, now).Continue(a, q.Group, q.Question, now).Observe(row.Text, now), a.Text
}

func scoreDialogues(t *testing.T, parser Parser, version, name string) dialogueReport {
	file := name
	if name == "field25clean" || name == "field25barrier" {
		file = "field25audit"
	}
	f, err := os.Open(filepath.Join("../../ai/data/evaluation/dialogue", file+".tsv"))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	reader := csv.NewReader(f)
	reader.Comma = '\t'
	reader.FieldsPerRecord = 7
	if name != "legacy" && name != "unseen" && name != "recheck" {
		reader.FieldsPerRecord = 8
	}
	if name == "field19" || name == "field20" || name == "field21" || name == "field21b" ||
		name == "field22" || name == "field22fault" || name == "field23" || name == "field23b" ||
		name == "field23c" || name == "field23d" || name == "field24" || name == "field24b" || name == "field24fault" ||
		strings.HasPrefix(name, "field25") || strings.HasPrefix(name, "field26") || name == "field27" || name == "mistakes" {
		reader.FieldsPerRecord = 9
	}
	rows, err := reader.ReadAll()
	if err != nil {
		t.Fatal(err)
	}
	now := dialogueClock()
	days := dialogueLessons(now)
	var report dialogueReport
	var m DayMemory
	var id string
	complete := map[string]bool{}
	for _, r := range rows {
		if r[0] != id {
			id = r[0]
			if _, ok := complete[id]; ok {
				t.Fatalf("non-contiguous case %s", id)
			}
			complete[id] = true
			m = DayMemory{}
		}
		offset, err := strconv.Atoi(r[3])
		if err != nil {
			t.Fatal(err)
		}
		minutes, err := strconv.Atoi(r[5])
		if err != nil {
			t.Fatal(err)
		}
		want := DayQuery{Group: r[2], Offset: offset, Question: Question{Kind: r[4], Minutes: minutes, LessonAt: r[6]}}
		if strings.HasPrefix(r[4], "ask.") {
			want = DayQuery{Pending: strings.TrimPrefix(r[4], "ask.")}
		}
		if want.Group == "-" {
			want.Group = ""
		}
		if want.Question.Kind == "day" {
			want.Question.Kind = ""
		}
		if want.Question.LessonAt == "-" {
			want.Question.LessonAt = ""
		}
		if len(r) == 9 && r[8] != "-" {
			want.Question.Subject = r[8]
		}
		if name == "mistakes" {
			m = injectedMemory(t, want, r[7], now)
		}
		if name == "field24fault" && r[7] != "follow" {
			m = delayedMemory(t, want, r[7], now)
		}
		if file == "field25audit" {
			mode := strings.TrimPrefix(name, "field25")
			if mode == "audit" {
				mode = "fault"
			}
			m, want = auditCase(t, mode+"."+r[7], want, now)
		}
		if name == "field22fault" && r[7] != "follow" {
			m = injectedMemory(t, want, r[7], now)
			m.Trail[0] = Topic{Group: want.Group, Date: now.AddDate(0, 0, want.Offset).Format(time.DateOnly), Question: want.Question}
		}
		row := parseTurn(t, parser, version, m, id, r[1], want, now)
		if len(r) >= 8 {
			row.Tag = r[7]
		}
		m, row.Answer = row.advance(days, now)
		if row.Match {
			report.Correct++
		} else {
			complete[id] = false
		}
		report.Turns = append(report.Turns, row)
	}
	for _, ok := range complete {
		if ok {
			report.Complete++
		}
	}
	report.Chains = len(complete)
	t.Logf("%s: %d/%d turns, %d/%d conversations", name, report.Correct, len(rows), report.Complete, report.Chains)
	return report
}

func (row dialogueResult) matches() bool {
	q, want := row.Got, row.Want
	if want.Pending != "" {
		return !row.Resolved && q.Pending == want.Pending
	}
	if want.Question.Kind == "skip" {
		return !row.Resolved
	}
	return row.Resolved && q.Group == want.Group && q.Offset == want.Offset && q.Question.Kind == want.Question.Kind &&
		q.Question.Minutes == want.Question.Minutes && q.Question.Subject == want.Question.Subject &&
		(want.Question.LessonAt == "" || q.Question.LessonAt == want.Question.LessonAt)
}

func replayErrors(t *testing.T, parser Parser, version string, before, current dialogueReport) dialogueReport {
	t.Helper()
	if len(before.Turns) != len(current.Turns) {
		t.Fatal("different dialogue length")
	}
	now := dialogueClock()
	var report dialogueReport
	for i, old := range before.Turns {
		test := current.Turns[i]
		if test.Case != old.Case || test.Text != old.Text || test.Want != old.Want || test.Tag != old.Tag {
			t.Fatal("dialogue fixtures changed")
		}
		if i == 0 || before.Turns[i-1].Case != old.Case || before.Turns[i-1].Match || old.Want.Question.Kind == "skip" || before.Turns[i-1].Want.Question.Kind == "skip" {
			continue
		}
		row := parseTurn(t, parser, version, old.Before, old.Case, old.Text, old.Want, now)
		row.Tag = old.Tag
		if row.Match {
			report.Correct++
		}
		report.Turns = append(report.Turns, row)
	}
	return report
}

func controlledErrors(t *testing.T, parser Parser, version string, fixture dialogueReport) dialogueReport {
	t.Helper()
	now := dialogueClock()
	confused := map[string]string{
		"first": "last", "last": "first", "current": "next", "next": "current",
		"gaps": "lunch", "lunch": "gaps", "": "count", "count": "", "span": "count",
	}
	var report dialogueReport
	for i, turn := range fixture.Turns {
		if i == 0 || fixture.Turns[i-1].Case != turn.Case {
			continue
		}
		prior := fixture.Turns[i-1].Want
		switch turn.Tag {
		case "topic":
			prior.Question.Kind = confused[prior.Question.Kind]
		case "date":
			prior.Offset = (prior.Offset + 1) % 7
			if prior.Offset == turn.Want.Offset {
				prior.Offset = (prior.Offset + 1) % 7
			}
		case "group":
			prior.Group = "6/990"
		case "minutes":
			prior.Question.Minutes = 55
		default:
			continue
		}
		prior.Question.LessonAt = ""
		m := (Answer{Date: now.AddDate(0, 0, prior.Offset)}).Memory(prior.Group, prior.Question, now)
		row := parseTurn(t, parser, version, m, turn.Case, turn.Text, turn.Want, now)
		row.Tag = turn.Tag
		if row.Match {
			report.Correct++
		}
		report.Turns = append(report.Turns, row)
	}
	return report
}

func retryWrongAnswers(t *testing.T, parser Parser, version, path string, baseline dialogueReport) dialogueReport {
	t.Helper()
	f, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	reader := csv.NewReader(f)
	reader.Comma = '\t'
	reader.FieldsPerRecord = 2
	inputs, err := reader.ReadAll()
	if err != nil {
		t.Fatal(err)
	}
	now := dialogueClock()
	days := dialogueLessons(now)
	var report dialogueReport
	for i, old := range baseline.Turns {
		if old.Match || !old.Resolved || old.Tag == "detail" || old.Tag == "outside" {
			continue
		}
		index := len(report.Turns)
		if index >= len(inputs) || inputs[index][0] != strconv.Itoa(i+1) {
			t.Fatalf("no matching retry for baseline turn %d", i+1)
		}
		before, _ := old.advance(days, now)
		row := parseTurn(t, parser, version, before, old.Case, inputs[index][1], old.Want, now)
		row.Tag = old.Tag
		if row.Match {
			report.Correct++
		}
		report.Turns = append(report.Turns, row)
	}
	if len(report.Turns) != len(inputs) {
		t.Fatal("different baseline for retries")
	}
	return report
}

type withoutHistory struct{ Parser }

func (p withoutHistory) Parse(ctx context.Context, req Request) (Analysis, error) {
	req.History = nil
	return p.Parser.Parse(ctx, req)
}

func replayDecisions(t *testing.T, parser Parser, version string, before dialogueReport) dialogueReport {
	t.Helper()
	now := dialogueClock()
	var report dialogueReport
	for _, old := range before.Turns {
		if old.Network == nil || !old.Resolved || !old.Before.active(now) {
			continue
		}
		replayed := parseTurn(t, parser, version, old.Before, old.Case, old.Text, old.Want, now)
		replayed.Tag = old.Tag
		if replayed.Match {
			report.Correct++
		}
		report.Turns = append(report.Turns, replayed)
	}
	return report
}

func reportDialogues(t *testing.T, parser Parser, version string) {
	path := os.Getenv("SCHEDULER_AI_DIALOG_REPORT")
	if path == "" {
		t.Skip("set SCHEDULER_AI_DIALOG_REPORT to save a dialogue evaluation")
	}
	data := map[string]any{"version": version}
	var replay map[string]json.RawMessage
	if source := os.Getenv("SCHEDULER_AI_REPLAY"); source != "" {
		body, err := os.ReadFile(source)
		if err != nil {
			t.Fatal(err)
		}
		if err = json.Unmarshal(body, &replay); err != nil {
			t.Fatal(err)
		}
		data["replayed_version"] = replay["version"]
	}
	data["mistakes"] = scoreDialogues(t, parser, version, "mistakes")
	for _, name := range []string{"legacy", "unseen", "recheck", "long", "extended", "recovery", "conflicts",
		"blind", "judgement", "field16", "field17", "field18", "field19", "field20", "field21", "field21b",
		"field22", "field22fault", "field23", "field23b", "field23c", "field23d", "field24", "field24b", "field24fault",
		"field25", "field25b", "field25audit", "field25clean", "field25barrier", "field26", "field26b", "field27"} {
		current := scoreDialogues(t, parser, version, name)
		data[name] = current
		if name == "field22" && os.Getenv("SCHEDULER_AI_EXPECT_REVIEW") == "1" {
			checked := 0
			for _, row := range current.Turns {
				if row.Case == "5" {
					checked++
					if !row.Match {
						t.Errorf("independent rollback failed on %q: %+v", row.Text, row.Got)
					}
				}
			}
			if checked != 8 {
				t.Errorf("expected 8 rollback steps, got %d", checked)
			}
		}
		if name == "recovery" {
			data["controlled"] = controlledErrors(t, parser, version, current)
		}
		if replay[name] != nil {
			var before dialogueReport
			if err := json.Unmarshal(replay[name], &before); err != nil {
				t.Fatal(err)
			}
			data[name+"_replayed"] = replayErrors(t, parser, version, before, current)
			data[name+"_decisions"] = replayDecisions(t, parser, version, before)
			if retry := os.Getenv("SCHEDULER_AI_RETRIES"); retry != "" && name == "recovery" {
				data["retries"] = retryWrongAnswers(t, parser, version, retry, before)
			}
		}
		data[name+"_without_history"] = scoreDialogues(t, withoutHistory{parser}, version, name)
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	enc := json.NewEncoder(f)
	enc.SetIndent("", "  ")
	if err := enc.Encode(data); err != nil {
		t.Fatal(err)
	}
}
