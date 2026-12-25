package discipline

import (
	"math"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

const (
	present = Width + iota
	repeated
	hasLessons
	requestTail
	titlePrefix
	matchesHint
	competing
	otherScheduled
	EvidenceWidth
)

type Evidence [EvidenceWidth]float64

func trailingRequest(words []string) int {
	for i := 1; i < len(words); i++ {
		switch words[i] {
		case "дай", "дайте", "скинь", "выведи", "распиши", "перечисли", "жду", "глянем", "сосчитай", "напиши", "погляди", "проверь", "уточни", "чекни", "подкинь", "поищи", "найди", "назови", "считай", "посмотри", "покажи", "поможешь", "подскажи", "поясни", "расскажи", "стоит", "стоят", "сегодняшние", "плиз", "хочется", "им", "нам", "меня", "ага", "так", "аналогично":
			return i
		}
	}
	return len(words)
}

func fullMatch(x Features) bool {
	return x[6] == 1 && x[7] == 1 && x[3] >= .8
}

func prefix(title, query []string) bool {
	if len(query) < 2 || len(query) >= len(title) {
		return false
	}
	n := 0
	for i, word := range query {
		if similarity(title[i], word) < .85 {
			return false
		}
		if len([]rune(word)) > 2 {
			n++
		}
	}
	return n >= 2
}

func Ground(text, subject string, items []Candidate, scheduled []string) []Evidence {
	seen := map[string]int{}
	for _, title := range scheduled {
		seen[searchtext.TokenKey(title)]++
	}
	hint := searchtext.Tokens(subject)
	raw := phrase(text, subject)
	key := trailingRequest(raw)
	query := raw[:key]
	rows := make([]Evidence, len(items))
	for i, item := range items {
		title := searchtext.Tokens(item.Name)
		count := seen[searchtext.TokenKey(item.Name)]
		x := item.X
		if key < len(raw) {
			x = features(title, query, hint, false)
		}
		copy(rows[i][:Width], x[:])
		rows[i][present] = flag(count > 0)
		rows[i][repeated] = flag(count > 1)
		rows[i][hasLessons] = flag(len(scheduled) > 0)
		rows[i][requestTail] = flag(key < len(raw))
		rows[i][titlePrefix] = flag(prefix(title, query))
		rows[i][matchesHint] = flag(fullMatch(features(title, hint, hint, false)))
	}
	for i := range rows {
		for j := range rows {
			if i == j || rows[j][6] != 1 || rows[j][3] < .8 {
				continue
			}
			if rows[j][7] == 1 || rows[i][7] != 1 && (rows[j][titlePrefix] == 1 || rows[j][present] == 1) {
				rows[i][competing] = 1
			}
			rows[i][otherScheduled] = max(rows[i][otherScheduled], rows[j][present])
		}
	}
	return rows
}

func Grounded(items []Candidate, evidence []Evidence, scores []float64, fallback Decision) (Decision, bool) {
	if len(items) == 0 || len(scores) != len(items)+1 || len(evidence) != len(items) {
		return Decision{}, false
	}
	sum, best := 0.0, 0
	for i, p := range scores {
		if math.IsNaN(p) || p < 0 || p > 1 {
			return Decision{}, false
		}
		sum += p
		if p > scores[best] {
			best = i
		}
	}
	if math.Abs(sum-1) > .0001 {
		return Decision{}, false
	}
	if fallback.Name != "" || best == len(items) || scores[best] < .9 {
		return fallback, true
	}
	row := evidence[best]
	if row[competing] != 0 || len(items) == Limit {
		return fallback, true
	}
	recovered := row[requestTail] == 1 && fullMatch(Features(row[:Width])) && row[5] == 1
	shortened := row[titlePrefix] == 1 && row[present] == 1
	if recovered || shortened {
		return Decision{Name: items[best].Name}, true
	}
	return fallback, true
}
