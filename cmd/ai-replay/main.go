package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"io"
	"os"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type bridge struct {
	catalog bool
	in      *json.Decoder
	out     *json.Encoder
	err     error
}

func (b *bridge) Parse(_ context.Context, req assistant.Request) (assistant.Analysis, error) {
	var result assistant.Analysis
	if b.err = b.out.Encode(req); b.err == nil {
		b.err = b.in.Decode(&result)
	}
	return result, b.err
}

func (b *bridge) Rank(_ context.Context, req assistant.CatalogRequest) (assistant.CatalogScores, error) {
	var result assistant.CatalogScores
	if b.err = b.out.Encode(req); b.err == nil {
		b.err = b.in.Decode(&result)
	}
	return result, b.err
}

type sessionLesson struct {
	Subject, Start, End string
}

type timetable map[string]map[int][]sessionLesson

func (s timetable) forGroup(group string, now time.Time) map[time.Time][]domain.Lesson {
	data := map[time.Time][]domain.Lesson{}
	for offset, lessons := range s[searchtext.TokenKey(group)] {
		date := helpers.NormalizeDate(now.AddDate(0, 0, offset))
		for _, session := range lessons {
			l := domain.Lesson{Subject: session.Subject, TimeStart: session.Start, TimeEnd: session.End}
			data[date] = append(data[date], l)
		}
	}
	return data
}

type outcome struct {
	Lessons  *int     `json:",omitempty"`
	Prompt   string   `json:",omitempty"`
	Options  []string `json:",omitempty"`
	Matched  []string `json:",omitempty"`
	Query    assistant.DayQuery
	Resolved bool
}

func (b *bridge) run() error {
	defaultTime := time.Date(2026, 12, 21, 10, 5, 0, 0, time.FixedZone("MSK", 10800))
	days := map[time.Time][]domain.Lesson{}
	for i := range 7 {
		days[helpers.NormalizeDate(defaultTime.AddDate(0, 0, i))] = []domain.Lesson{
			{Subject: "Геометрия", TimeStart: "08:00", TimeEnd: "09:30"},
			{Subject: "Физика", TimeStart: "09:55", TimeEnd: "11:25"},
			{Subject: "Алгебра", TimeStart: "12:05", TimeEnd: "13:35"},
		}
	}
	for {
		var batch struct {
			Messages, Names []string
			University      string
			Schedule        timetable
			Monday          string
			Legacy          bool
		}
		var input any = &batch.Messages
		if b.catalog {
			input = &batch
		}
		if err := b.in.Decode(input); err != nil {
			if errors.Is(err, io.EOF) {
				return nil
			}
			return err
		}
		now := defaultTime
		if batch.Schedule != nil {
			if batch.Monday != "" {
				day, err := time.ParseInLocation(time.DateOnly, batch.Monday, now.Location())
				if err != nil || day.Weekday() != time.Monday {
					return errors.New("invalid schedule week")
				}
				now = day.Add(10*time.Hour + 5*time.Minute)
			}
			normalized := timetable{}
			for key, rows := range batch.Schedule {
				normalized[searchtext.TokenKey(key)] = rows
			}
			batch.Schedule = normalized
		}
		var memory assistant.DayMemory
		for _, text := range batch.Messages {
			req, ok := memory.FollowUp(text, now)
			if !ok {
				req, ok = memory.Parse(context.Background(), b, text, now)
				if b.err != nil {
					return b.err
				}
			}
			q, resolved := req.Resolve(now, memory)
			var response outcome
			data := days
			var scheduled []string
			if batch.Schedule != nil {
				data = batch.Schedule.forGroup(q.Group, now)
				scheduled = assistant.ScheduledSubjects(data, now.AddDate(0, 0, q.Offset))
			}
			if ok && resolved && b.catalog && !batch.Legacy {
				q.Question = memory.SubjectHint(q.Question, text, now)
			}
			if ok && resolved && b.catalog && q.Question.Subject != "" {
				if !batch.Legacy {
					checked, prompt, err := memory.VerifySchedule(context.Background(), b, "", text, q.Question, batch.Names, scheduled, batch.University)
					if err != nil {
						return err
					}
					response.Prompt, response.Options = prompt.Text, prompt.Choices
					resolved = prompt.Text == ""
					q.Question = checked
				}
				if resolved {
					for _, name := range batch.Names {
						if q.Question.MatchesSubject(name) {
							response.Matched = append(response.Matched, name)
						}
					}
				}
			}
			if ok && resolved {
				if scheduled != nil {
					response.Lessons = new(int)
					for _, title := range scheduled {
						if q.Question.MatchesSubject(title) {
							*response.Lessons++
						}
					}
				}
				answer := assistant.Answer{Date: now.AddDate(0, 0, q.Offset)}
				if q.Question.Specific() {
					answer = q.Question.Answer(data, answer.Date, now, false)
				}
				memory = memory.Repaired(q, now).Continue(answer, q.Group, q.Question, now).Observe(text, now)
			} else if response.Prompt == "" {
				memory, _ = memory.Clarify(q, now)
			}
			response.Query, response.Resolved = q, ok && resolved
			if err := b.out.Encode(response); err != nil {
				return err
			}
		}
	}
}

func main() {
	catalog := flag.Bool("catalog", false, "check subject filters against supplied university disciplines")
	flag.Parse()
	b := bridge{catalog: *catalog, in: json.NewDecoder(os.Stdin), out: json.NewEncoder(os.Stdout)}
	if err := b.run(); err != nil {
		panic(err)
	}
}
