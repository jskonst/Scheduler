package searchtext

import (
	"strings"
	"unicode/utf8"
)

var disciplineEndings = []struct {
	form  string
	cases []string
}{
	{"ый", []string{"ому", "ого", "ым"}},
	{"ой", []string{"ому", "ого", "ым"}},
	{"ий", []string{"ему", "его", "им", "ому", "ого"}},
	{"ое", []string{"ому", "ого", "ым"}},
	{"ее", []string{"ему", "его", "им"}},
	{"ая", []string{"ой", "ей", "ую"}},
	{"яя", []string{"ей", "юю"}},
	{"ые", []string{"ым", "ых", "ыми"}},
	{"ок", []string{"ку", "ка", "ке", "ком"}},
	{"ие", []string{"им", "их", "ими"}},
	{"ы", []string{"ам", "ами"}},
	{"и", []string{"ам", "ям", "ами", "ями"}},
}

func disciplineCase(candidate, query string) bool {
	for _, ending := range disciplineEndings {
		stem, ok := strings.CutSuffix(candidate, ending.form)
		if !ok || utf8.RuneCountInString(stem) < 3 {
			continue
		}
		for _, suffix := range ending.cases {
			if stem+suffix == query {
				return true
			}
		}
	}
	return false
}
