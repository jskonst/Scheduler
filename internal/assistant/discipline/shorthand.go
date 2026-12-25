package discipline

import (
	"math"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

const (
	localForm = iota
	commonForm
	abbreviation
	fused
	nearLocal
	nearCommon
	nearFused
	initialsWithLinks
	sharedPrefix
	lengthRatio
	wordCount
	foreignOnly
	onDay
	related
	hasExact
	hasCompetition
	ShorthandWidth
)

type Signals [ShorthandWidth]float64

type Reading struct {
	Name string
	X    Signals
}

func closeForm(a, b []rune) bool {
	if len(a) < 5 || len(b) < 5 || len(a) > len(b)+1 || len(b) > len(a)+1 {
		return false
	}
	if len(a) > len(b) {
		a, b = b, a
	}
	for i, r := range a {
		if r == b[i] {
			continue
		}
		if len(a) < len(b) {
			return string(a[i:]) == string(b[i+1:])
		}
		return string(a[i+1:]) == string(b[i+1:]) ||
			i+1 < len(a) && a[i] == b[i+1] && a[i+1] == b[i] && string(a[i+2:]) == string(b[i+2:])
	}
	return len(a) != len(b)
}

func compounds(words []string, key string) (bool, bool) {
	if len(words) != 2 || len([]rune(key)) < 5 {
		return false, false
	}
	a, b, q := []rune(words[0]), []rune(words[1]), []rune(key)
	near := false
	for i := 2; i <= min(6, len(a)); i++ {
		for j := 2; j <= min(6, len(b)); j++ {
			if i+j < 5 || i+j+2 < len(q) || i+j > len(q)+1 || i == len(a) && j == len(b) {
				continue
			}
			short := string(a[:i]) + string(b[:j])
			if key == short || key == short+"у" || key == short+"а" || key == short+"е" || key == short+"ы" {
				return true, false
			}
			if !near && len(q) >= 7 && i >= 3 && j >= 3 && closeForm(q, []rune(short)) {
				near = true
			}
		}
	}
	return false, near
}

func signal(key, university, title string, day map[string]bool) Signals {
	var x Signals
	q := []rune(key)
	for i, scope := range []string{university, ""} {
		if i == 0 && scope == "" {
			continue
		}
		for _, form := range byScope[scope][title] {
			if form == key {
				x[i] = 1
			} else if closeForm(q, []rune(form)) {
				x[i+nearLocal] = 1
			}
		}
	}
	words := strings.Fields(title)
	var main []string
	var initials, full strings.Builder
	for _, w := range words {
		r, _ := utf8.DecodeRuneInString(w)
		full.WriteRune(r)
		switch w {
		case "и", "в", "для", "с", "на", "по", "о", "из", "к":
			continue
		}
		initials.WriteRune(r)
		main = append(main, w)
	}
	x[abbreviation] = flag(initials.String() == key && len(main) >= 2)
	x[initialsWithLinks] = flag(full.String() == key && len(words) >= 2)
	joined, near := compounds(main, key)
	x[fused], x[nearFused] = flag(joined), flag(near)
	root := []rune(strings.ReplaceAll(title, " ", ""))
	n := 0
	for n < min(len(q), len(root)) && q[n] == root[n] {
		n++
	}
	x[sharedPrefix] = float64(n) / float64(len(q))
	x[lengthRatio] = float64(min(len(q), len(root))) / float64(max(len(q), len(root)))
	x[wordCount] = float64(min(len(words), 6)) / 6
	if localTitles[title][key] && x[localForm]+x[commonForm]+x[abbreviation]+x[initialsWithLinks] == 0 {
		x[foreignOnly] = 1
		x[fused], x[nearFused], x[nearCommon], x[nearLocal] = 0, 0, 0, 0
	}
	x[onDay] = flag(day[title])
	return x
}

func strength(x Signals) int {
	switch {
	case x[localForm] > 0:
		return 4
	case x[commonForm]+x[abbreviation]+x[initialsWithLinks] > 0:
		return 3
	case x[fused] > 0:
		return 2
	case x[nearLocal]+x[nearCommon]+x[nearFused] > 0:
		return 1
	}
	return 0
}

func Readings(university, text, subject string, names, scheduled []string) []Reading {
	words := phrase(text, subject)
	if initialism := searchtext.Tokens(subject); strings.Contains(subject, ".") && len(initialism) >= 2 && len(initialism) <= 8 {
		if utf8.RuneCountInString(strings.Join(initialism, "")) == len(initialism) {
			words = []string{strings.Join(initialism, "")}
		}
	}
	words = words[:trailingRequest(words)]
	for i := 1; i < len(words); i++ {
		switch words[i] {
		case "глянуть", "глянём", "узнать", "напомнить", "посмотреть", "посчитать", "скинуть", "глянешь", "расскажешь", "подскажешь", "покажешь", "скинешь", "проверишь", "напомнишь", "будет", "будут", "пожалуйста", "пж", "сегодня", "завтра", "послезавтра":
			words = words[:i]
		}
	}
	if len(words) == 0 || len(words) > 5 {
		return nil
	}
	key := strings.Join(words, "")
	query := strings.Join(words, " ")
	if n := utf8.RuneCountInString(key); n < 2 || n > 22 || strings.ContainsAny(key, "0123456789") {
		return nil
	}
	switch key {
	case "по", "на", "из", "за", "не", "ее", "во", "же", "ли", "но", "их", "от", "со", "до", "мы", "вы", "об", "им", "он", "она", "его", "нему", "ней", "ним", "мне", "нас", "них", "всем", "все", "парам", "пары", "сколько", "дням", "времени", "расписанию", "порядку":
		return nil
	}
	day := map[string]bool{}
	for _, name := range scheduled {
		day[searchtext.TokenKey(name)] = true
	}
	var rows []Reading
	best, ties := 0, 0
	seen := map[string]bool{}
	for _, name := range names {
		title := searchtext.TokenKey(name)
		if title == query {
			return nil
		}
		if title == "" || seen[title] {
			continue
		}
		seen[title] = true
		x := signal(key, university, title, day)
		p := strength(x)
		if p > best {
			best, ties = p, 0
		}
		if p == best {
			ties++
		}
		if p > 0 || x[sharedPrefix] >= .4 || x[foreignOnly] == 1 {
			rows = append(rows, Reading{name, x})
		}
	}
	if best == 0 && len(rows) == 0 {
		return nil
	}
	sort.Slice(rows, func(i, j int) bool {
		a, b := rows[i], rows[j]
		if strength(a.X) != strength(b.X) {
			return strength(a.X) > strength(b.X)
		}
		if a.X[sharedPrefix] != b.X[sharedPrefix] {
			return a.X[sharedPrefix] > b.X[sharedPrefix]
		}
		return a.Name < b.Name
	})
	rows = rows[:min(len(rows), 12)]
	for i := range rows {
		rows[i].X[related] = flag(strength(rows[i].X) < best)
		rows[i].X[hasExact] = flag(best >= 3)
		rows[i].X[hasCompetition] = flag(ties > 1)
	}
	return rows
}

func Interpret(rows []Reading, probabilities []float64, fallback Decision) (Decision, bool) {
	if len(rows) == 0 || len(probabilities) != len(rows)+1 {
		return Decision{}, false
	}
	sum, best := 0., 0
	for i, p := range probabilities {
		if math.IsNaN(p) || p < 0 || p > 1 {
			return Decision{}, false
		}
		sum += p
		if p > probabilities[best] {
			best = i
		}
	}
	if math.Abs(sum-1) > .0001 {
		return Decision{}, false
	}
	maximum := strength(rows[0].X)
	if maximum == 0 {
		for _, row := range rows {
			if row.X[foreignOnly] == 1 && fallback.Name == row.Name {
				return Decision{}, true
			}
		}
		return fallback, true
	}
	if rows[0].X[hasCompetition] == 1 {
		if maximum == 1 && fallback.Name != "" {
			return fallback, true
		}
		var options []string
		for _, item := range rows {
			if strength(item.X) == maximum && len(options) < 5 {
				options = append(options, item.Name)
			}
		}
		return Decision{Options: options}, true
	}
	if fallback.Name != "" && maximum < 3 {
		return fallback, true
	}
	if best < len(rows) && probabilities[best] >= .9 && strength(rows[best].X) == maximum {
		x := rows[best].X
		if x[nearFused] == 0 || x[nearCommon]+x[nearLocal] > 0 || maximum >= 2 || x[onDay] == 1 {
			return Decision{Name: rows[best].Name}, true
		}
	}
	return fallback, true
}
