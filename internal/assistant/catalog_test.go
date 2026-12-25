package assistant

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type catalogStub struct {
	Parser
	prob float64
}

func (stub catalogStub) Rank(_ context.Context, input CatalogRequest) (CatalogScores, error) {
	out := CatalogScores{Version: "test"}
	for range input.Rows {
		out.Scores = append(out.Scores, []float64{1 - stub.prob, 0, stub.prob})
	}
	return out, nil
}

func TestCatalogBeforeAnswer(t *testing.T) {
	names := []string{"Физика", "Ядерная физика", "Физика плазмы", "Теория игр", "Теория чисел", "Высшая математика",
		"Механика", "Механика в строительстве", "Анализ данных", "Аналитическая динамика", "Информатика"}
	for _, c := range []struct {
		text, hint, want string
		choices          int
	}{
		{"сколько пар по физике завтра", "физике", "Физика", 0},
		{"по физике плазмы у 4/148", "физике", "Физика плазмы", 0},
		{"по механике в строительстве в среду", "механике", "Механика в строительстве", 0},
		{"по теории игр на пятницу", "игр", "Теория игр", 0},
		{"когда лекция по физике плазмы закончится?", "физике плазмы закончится", "Физика плазмы", 0},
		{"по теории игр какая пара первая", "игр", "Теория игр", 0},
		{"во сколько занятие по механике начнётся", "механике", "Механика", 0},
		{"сколько по физике плазмы получается?", "физике плазмы", "Физика плазмы", 0},
		{"по теории игр для ПС-15", "теории игр", "Теория игр", 0},
		{"по теории", "теории", "", 2},
		{"по инженерной механике", "механике", "", 1},
		{"по вышке", "вышке", "Высшая математика", 0},
		{"по инфе", "инфе", "Информатика", 0},
		{"по АД", "АД", "", 2},
		{"по экологии", "экологии", "", 0},
		{"по инфор", "инфор", "", 1},
	} {
		q, r, err := CheckSubject(t.Context(), catalogStub{prob: .99}, "test", c.text, Question{Subject: c.hint}, names)
		if err != nil || c.want != "" && (!q.Catalog || q.Subject != c.want || r.Text != "") || c.want == "" && (r.Text == "" || len(r.Choices) != c.choices) {
			t.Errorf("%s => %+v %+v %v", c.text, q, r, err)
		}
	}
	q := Question{Kind: "count", Subject: "Физика", Catalog: true}
	now := time.Date(2026, 12, 22, 0, 0, 0, 0, time.UTC)
	days := map[time.Time][]domain.Lesson{now: {
		{Subject: "ФИЗИКА", TimeStart: "09:00", TimeEnd: "10:00"},
		{Subject: "Ядерная физика", TimeStart: "11:00", TimeEnd: "12:00"},
	}}
	if a := q.Answer(days, now, now, false); !strings.Contains(a.Text, "— 1") {
		t.Fatal(a)
	}
	_, r, err := CheckSubject(t.Context(), nil, "", "а завтра?", q, names[1:])
	if err != nil || !strings.Contains(r.Text, "больше нет") {
		t.Fatal(r, err)
	}
	q.Catalog = false
	_, r, err = CheckSubject(t.Context(), catalogStub{prob: .54}, "test", "физика", q, names)
	if err != nil || len(r.Choices) == 0 {
		t.Fatal(r, err)
	}
	_, _, err = CheckSubject(t.Context(), catalogStub{prob: .99}, "wrong", "физика", q, names)
	if !errors.Is(err, ErrProtocol) {
		t.Fatal(err)
	}
}

func TestCatalogHints(t *testing.T) {
	m := DayMemory{Question: Question{Subject: "Чертёж", Catalog: true}}
	names := []string{"Чертёж", "Рисунок"}
	_, prompt, err := m.VerifySubject(t.Context(), nil, "", "по печати", Question{Subject: "печати"}, names)
	if err != nil || prompt.Text == "" || !m.AwaitSubject {
		t.Fatal(prompt, err)
	}
	_, prompt, err = m.VerifySubject(t.Context(), nil, "", "а завтра?", m.Question, names)
	if err != nil || prompt.Text == "" || m.Question.Subject != "Чертёж" {
		t.Fatal(prompt, err)
	}
	q2, prompt, err := m.VerifySubject(t.Context(), catalogStub{prob: .99}, "", "по рисунку", Question{Subject: "рисунку"}, names)
	if err != nil || prompt.Text != "" || q2.Subject != "Рисунок" || m.AwaitSubject {
		t.Fatal(q2, prompt, err)
	}
	for _, text := range []string{"что по парам", "по этому предмету", "а по нему?", "по плану на завтра", "по расписанию", "по итогу сколько", "всё по порядку", "про количество пар"} {
		if q := (Question{}).WithSubjectHint(text); q.Subject != "" {
			t.Errorf("%s: %+v", text, q)
		}
	}
	q := (Question{Kind: "lunch"}).WithSubjectHint("Сколько пар по праву завтра?")
	if q.Subject != "праву" || q.Kind != "count" {
		t.Fatal(q)
	}
}

func checkSnapshot(t *testing.T, client *Client, version string) {
	path := os.Getenv("SCHEDULER_AI_CATALOG")
	if path == "" {
		t.Skip("no university snapshot")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	if err = json.Unmarshal(data, &names); err != nil || len(names) == 0 {
		t.Fatal(err)
	}
	for _, mode := range []string{"literal", "typo"} {
		before, after, ask, wrong, total := 0, 0, 0, 0, 0
		for _, name := range names {
			hint := name
			if mode == "typo" {
				w := searchtext.Tokens(name)
				for i, v := range w {
					token := []rune(v)
					if len(token) > 5 && token[2] != token[3] {
						token[2], token[3] = token[3], token[2]
						w[i] = string(token)
						hint = strings.Join(w, " ")
						break
					}
				}
				if hint == name {
					continue
				}
			}
			total++
			raw := Question{Subject: hint}
			matches := map[string]bool{}
			for _, n := range names {
				if raw.MatchesSubject(n) {
					matches[searchtext.TokenKey(n)] = true
				}
			}
			if len(matches) == 1 && matches[searchtext.TokenKey(name)] {
				before++
			}
			q, r, err := CheckSubject(t.Context(), client, version, "покажи занятия по "+hint+" завтра", raw, names)
			if err != nil {
				t.Fatal(err)
			}
			if r.Text != "" {
				ask++
			} else if q.MatchesSubject(name) && q.Catalog {
				after++
			} else {
				wrong++
				t.Errorf("%s => %s", hint, q.Subject)
			}
		}
		t.Logf("%s total=%d before=%d after=%d clarify=%d wrong=%d", mode, total, before, after, ask, wrong)
		if after < before {
			t.Errorf("catalog regression for %s", mode)
		}
	}
}
