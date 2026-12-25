package assistant

import (
	"context"
	"errors"
	"math"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
)

type evidenceStub struct {
	catalogStub
	choose func(CatalogRequest) []float64
}

func (s evidenceStub) Rank(ctx context.Context, req CatalogRequest) (CatalogScores, error) {
	out, err := s.catalogStub.Rank(ctx, req)
	out.Plans = s.choose(req)
	return out, err
}

func TestScheduleEvidenceBeforeMemory(t *testing.T) {
	names := []string{"Математика", "Теория случайных процессов", "История математики"}
	old := Question{Kind: "first", Subject: names[0], Catalog: true}
	m := DayMemory{Question: old}
	day := time.Date(2026, 9, 17, 0, 0, 0, 0, time.UTC)
	data := map[time.Time][]domain.Lesson{
		day:                  {{Subject: names[1]}, {Subject: names[1]}},
		day.AddDate(0, 0, 1): {{Subject: names[0]}},
	}
	req := Question{Kind: "count", Subject: "теории случайных"}
	text := "Сколько пар по теории случайных?"
	calls := 0
	stub := evidenceStub{catalogStub{prob: .99}, func(input CatalogRequest) []float64 {
		calls++
		if len(input.Evidence) == 0 || len(input.Evidence) != len(input.Rows) {
			t.Fatal(input)
		}
		p := make([]float64, len(input.Rows)+1)
		p[0] = 1
		return p
	}}
	for _, n := range []int{1, 2, 0} {
		scheduled := ScheduledSubjects(data, day.AddDate(0, 0, n))
		if scheduled == nil {
			t.Fatal("empty schedule must differ from unavailable evidence")
		}
		q, prompt, err := m.VerifySchedule(t.Context(), stub, "test", text, req, names, scheduled)
		if err != nil || m.Question != old || m.AwaitSubject != (n != 0) {
			t.Fatal(n, err, m)
		}
		if n == 0 && (prompt.Text != "" || !q.Catalog || q.Subject != names[1] || q.Kind != "count") {
			t.Fatal(q, prompt)
		}
		if n != 0 && len(prompt.Choices) == 0 {
			t.Fatal(prompt)
		}
	}
	checked, prompt, err := m.VerifySchedule(t.Context(), stub, "test", "а сегодня?", old, names, []string{names[2]})
	if err != nil || prompt.Text != "" || checked != old || calls != 3 {
		t.Fatal(checked, prompt, err, calls)
	}
	names = append(names, "Теория случайных величин")
	_, prompt, err = m.VerifySchedule(t.Context(), stub, "test", text, req, names, []string{names[1]})
	if err != nil || len(prompt.Choices) != 2 || m.Question != old {
		t.Fatal(prompt, err, m)
	}
}

func TestGroundedDecisions(t *testing.T) {
	stub := evidenceStub{catalogStub{prob: .99}, func(input CatalogRequest) []float64 {
		p := make([]float64, len(input.Rows)+1)
		p[0] = 1
		return p
	}}
	for _, item := range []struct {
		raw  string
		want string
	}{
		{"физике дай", "Физика"},
		{"физике", "Физика"},
		{"физике моря", ""},
		{"прикладной", ""},
	} {
		names := []string{"Физика", "Прикладная физика", "Физика плазмы"}
		q, prompt, err := checkSubject(t.Context(), stub, "test", "по "+item.raw+" пары",
			Question{Subject: item.raw}, names, []string{names[1], names[2]})
		if err != nil || item.want != "" && (q.Subject != item.want || !q.Catalog || prompt.Text != "") ||
			item.want == "" && prompt.Text == "" {
			t.Fatal(item, q, prompt, err)
		}
	}
}

func TestInvalidScheduleEvidence(t *testing.T) {
	q := Question{Subject: "теории чисел"}
	for _, scores := range [][]float64{{}, {1}, {-1, 2}, {.7, .5}, {math.NaN(), 0}} {
		m := DayMemory{Question: q}
		stub := evidenceStub{catalogStub{prob: .99}, func(CatalogRequest) []float64 { return scores }}
		_, _, err := m.VerifySchedule(t.Context(), stub, "test", "по теории чисел", q, []string{"Теория чисел"}, []string{})
		if !errors.Is(err, ErrProtocol) || m.AwaitSubject || m.Question != q {
			t.Fatal(scores, err, m)
		}
	}
}
