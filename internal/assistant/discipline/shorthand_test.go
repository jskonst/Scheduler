package discipline

import (
	"math"
	"testing"
)

func TestUniversityReadings(t *testing.T) {
	for _, test := range []struct {
		school, form, name string
		want               bool
	}{
		{"ivgpu", "инжухе", "Инженерная графика", true},
		{"ispu", "инжухе", "Инженерная графика", false},
		{"isuct", "коллоидке", "Коллоидная химия", true},
		{"ivgpu", "коллоидке", "Коллоидная химия", false},
		{"ispu", "релейке", "Релейная защита и автоматика", true},
		{"isuct", "релейке", "Релейная защита и автоматика", false},
		{"ispu", "архпра", "Архитектурное проектирование", false},
		{"ivgpu", "архпра", "Архитектурное проектирование", true},
		{"ispu", "тервреу", "Теория вероятностей", true},
		{"ispu", "приклмат", "Прикладная математика", true},
		{"isuct", "О. Х. А.", "Основы химического анализа", true},
		{"isuct", "ПиАХТ", "Процессы и аппараты химической технологии", true},
		{"ivgpu", "матёше", "Математика", true},
	} {
		rows := Readings(test.school, "А по "+test.form+" глянуть занятия?", test.form, []string{test.name}, nil)
		if got := len(rows) == 1 && strength(rows[0].X) > 0; got != test.want {
			t.Errorf("%+v: %v", test, rows)
		}
	}
	if !Standalone("ispu", "Релейка?") || Standalone("ivgpu", "релейка") || Standalone("", "/матан") {
		t.Fatal("scope")
	}
}

func TestAmbiguousAbbreviationAndInvalidScores(t *testing.T) {
	names := []string{"Строительные материалы", "Строительная механика"}
	rows := Readings("ivgpu", "по СМ", "см", names, names[:1])
	if len(rows) != 2 {
		t.Fatal(rows)
	}
	d, ok := Interpret(rows, []float64{1, 0, 0}, Decision{Name: names[0]})
	if !ok || d.Name != "" || len(d.Options) != 2 {
		t.Fatal(d, ok)
	}
	for _, scores := range [][]float64{{1, 0}, {.9, .9, .1}, {math.NaN(), 0, 1}, {-.01, 1, .01}} {
		if _, ok := Interpret(rows, scores, Decision{}); ok {
			t.Fatal(scores)
		}
	}
	rows = Readings("ivgpu", "по бухучёту", "бухучёту", []string{"Бухгалтерский учет", "Бухгалтерский учет и аудит"}, nil)
	d, ok = Interpret(rows, []float64{.99, 0, .01}, Decision{Name: "Бухгалтерский учет"})
	if !ok || d.Name != "Бухгалтерский учет и аудит" {
		t.Fatal(d, rows)
	}
	rows = Readings("ispu", "по релейке", "релейке", []string{"Релейная защита и автоматика"}, nil)
	d, ok = Interpret(rows, []float64{.85, .15}, Decision{})
	if !ok || d.Name != "" {
		t.Fatal(d)
	}
}
