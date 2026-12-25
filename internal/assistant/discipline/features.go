package discipline

import (
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

const Width = 14
const Limit = 32

type Features [Width]float64

type Candidate struct {
	Name string
	X    Features
}

var aliases = map[string]string{
	"вышка": "высшая математика", "вышке": "высшая математика", "вышку": "высшая математика",
	"матан": "математический анализ", "матану": "математический анализ", "матанализ": "математический анализ",
	"тервер": "теория вероятностей", "терверу": "теория вероятностей",
	"линал": "линейная алгебра", "линалу": "линейная алгебра",
	"сопромат": "сопротивление материалов", "сопромату": "сопротивление материалов",
	"теормех": "теоретическая механика", "теормеху": "теоретическая механика",
	"прога": "программирование", "проге": "программирование", "прогу": "программирование",
	"физра": "физическая культура", "физре": "физическая культура",
	"инфа": "информатика", "инфе": "информатика",
}

func questionTail(w string) bool {
	switch w {
	case "можешь", "можете", "сможешь", "сможете", "подскажешь", "подскажете", "посмотришь", "посмотрите", "проверишь", "проверите", "посчитаешь", "посчитаете":
		return true
	case "какая", "какой", "какие", "какое", "какую", "каким", "какого", "каких", "получается", "выходит", "выйдет":
		return true
	}
	for _, stem := range []string{"начн", "начина", "законч", "заканчив", "кончит", "завершит", "стартует"} {
		if strings.HasPrefix(w, stem) {
			return true
		}
	}
	return false
}

func boundary(w string) bool {
	if questionTail(w) {
		return true
	}
	switch w {
	case "по", "про", "у", "на", "за", "для", "а", "но", "только", "в", "завтра", "сегодня", "послезавтра", "пожалуйста", "пж", "плиз", "мне", "там", "есть", "будет", "будут", "надо", "нужно", "когда", "сколько", "скок", "во", "особенно", "тоже", "если", "хочу", "именно", "вообще", "интересует", "тогда", "еще", "давай", "все", "сейчас", "что", "же", "их", "им", "это", "к", "я", "очень", "можно", "нужна", "среду", "пятницу", "субботу", "понедельник", "вторник", "четверг", "воскресенье":
		return true
	}
	for _, stem := range []string{"заняти", "лекци", "подскаж", "покаж", "посчит", "глянь", "групп", "спрашива", "перв", "последн", "расписани"} {
		if strings.HasPrefix(w, stem) {
			return true
		}
	}
	return w == "пары" || w == "пар" || w == "пара" || w == "парам" || strings.ContainsAny(w, "0123456789")
}

func connector(words []string, i int) bool {
	if i+1 >= len(words) || boundary(words[i+1]) {
		return false
	}
	if words[i] == "для" && i+2 < len(words) && strings.ContainsAny(words[i+2], "0123456789") {
		return false
	}
	switch words[i+1] {
	case "этот", "эту", "этом", "тот", "ту", "следующий", "следующую", "следующей", "неделю", "неделе", "день", "месяц", "среду", "пятницу", "нас", "них", "меня", "моей", "весь", "всю", "сколько", "выходных", "потока":
		return false
	}
	switch words[i] {
	case "в", "на", "для", "по", "к":
		return true
	}
	return false
}

func fragment(words []string, i int) []string {
	end := i + 1
	for end < len(words) && end <= i+32 {
		if boundary(words[end]) && !(end > i+1 && connector(words, end)) {
			break
		}
		end++
	}
	return words[i+1 : end]
}

func Hint(text string) string {
	words := searchtext.Tokens(text)
	for i, w := range words {
		if w != "по" {
			continue
		}
		part := fragment(words, i)
		if len(part) == 0 {
			continue
		}
		switch part[0] {
		case "расписанию", "итогу", "итогам", "факту", "датам", "списку", "предметам", "графику", "подгруппам", "очередности":
			return ""
		case "этому", "этой", "этот", "эту", "тому", "нему", "ней", "ним", "той", "его", "ее", "предмету", "предмет", "дисциплине", "дисциплину", "плану", "времени", "дням", "дате", "порядку", "твоему", "нашему", "моему", "нашей", "моей", "всему", "всем", "подгруппе", "аудиториям", "очереди", "предыдущему", "прошлому", "прежнему":
			return ""
		}
		return strings.Join(part, " ")
	}
	return ""
}

func phrase(text, hint string) []string {
	raw := searchtext.Tokens(hint)
	if len(raw) == 0 {
		return nil
	}
	words := searchtext.Tokens(text)
	for i := 0; i < len(words); i++ {
		if words[i] != "по" && words[i] != "про" {
			continue
		}
		part := fragment(words, i)
		for _, token := range part {
			if token != raw[0] && token != raw[len(raw)-1] {
				continue
			}
			if len(raw) > len(part) {
				if questionTail(raw[len(part)]) {
					return part
				}
				switch raw[len(part)] {
				case "пожалуйста", "пж", "плиз", "завтра", "сегодня", "послезавтра", "у", "мне", "тоже", "там", "есть", "будет", "будут", "надо", "нужно", "когда", "сколько":
					return part
				default:
					return raw
				}
			}
			return part
		}
	}
	return raw
}

func flag(ok bool) float64 {
	if ok {
		return 1
	}
	return 0
}

func similarity(title, word string) float64 {
	if title == word {
		return 1
	}
	if utf8.RuneCountInString(word) < 3 || strings.ContainsAny(word+title, "0123456789") {
		return 0
	}
	if score, ok := searchtext.MatchDiscipline(title, word); ok {
		if score == 3 {
			return .95
		}
		if score == 2 && utf8.RuneCountInString(title)-utf8.RuneCountInString(word) > 2 {
			return .68
		}
		return .86
	}
	return 0
}

func features(title, query, hint []string, alias bool) Features {
	n, m := len(title), len(query)
	coverage, exact, first, strength := 0, 0, false, 0.0
	used := make([]bool, n)
	last, inOrder := -1, true
	for j, w := range query {
		best, pos := 0.0, -1
		for i, t := range title {
			if used[i] {
				continue
			}
			if s := similarity(t, w); s > best {
				best, pos = s, i
			}
		}
		if pos >= 0 {
			used[pos] = true
			coverage++
			if best == 1 {
				exact++
			}
			strength += best
			if j == 0 {
				first = pos == 0
			}
			inOrder = inOrder && last < pos
			last = pos
		}
	}
	if coverage == 0 {
		return Features{}
	}
	same := strings.Join(title, " ") == strings.Join(hint, " ")
	return Features{
		float64(coverage) / float64(m), float64(coverage) / float64(n),
		float64(exact) / float64(m), strength / float64(coverage),
		flag(first), flag(inOrder), flag(coverage == m), flag(coverage == n),
		flag(same), flag(alias), flag(len(hint) < m), flag(len(hint) > m),
		float64(min(coverage, 5)) / 5, flag(m == 1),
	}
}

func Candidates(text, subject string, names []string) []Candidate {
	hint := searchtext.Tokens(subject)
	query := phrase(text, subject)
	if len(query) == 0 || len(query) > 32 {
		return nil
	}
	alias := aliases[strings.Join(query, " ")]
	seen := map[string]bool{}
	var result []Candidate
	for _, name := range names {
		title := searchtext.Tokens(name)
		key := strings.Join(title, " ")
		if key == "" || seen[key] {
			continue
		}
		seen[key] = true
		words := query
		if alias != "" && key == alias {
			words = title
		}
		if len(query) == 1 && len(title) >= 2 && utf8.RuneCountInString(query[0]) >= 2 {
			var initials strings.Builder
			for _, part := range title {
				if part != "и" && part != "в" {
					r, _ := utf8.DecodeRuneInString(part)
					initials.WriteRune(r)
				}
			}
			if initials.String() == query[0] {
				words = title
			}
		}
		x := features(title, words, hint, alias != "" && key == alias || len(words) > len(query))
		if x[0] > 0 {
			result = append(result, Candidate{Name: name, X: x})
		}
	}
	sort.Slice(result, func(i, j int) bool {
		a, b := result[i].X, result[j].X
		sa, sb := 2*a[0]+a[1]+a[3], 2*b[0]+b[1]+b[3]
		if sa == sb {
			return result[i].Name < result[j].Name
		}
		return sa > sb
	})
	return result[:min(len(result), Limit)]
}
