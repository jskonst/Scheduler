package discipline

import (
	"math"
	"sort"
)

type Decision struct {
	Name    string
	Options []string
}

func Decide(items []Candidate, scores [][]float64) (Decision, bool) {
	if len(scores) != 0 && len(scores) != len(items) {
		return Decision{}, false
	}
	type match struct {
		name  string
		score float64
	}
	var full, suggestions []match
	for i, item := range items {
		x := item.X
		confidence, partial := 0.0, x[0]*x[1]
		if len(scores) != 0 {
			row := scores[i]
			if len(row) != 3 || math.Abs(row[0]+row[1]+row[2]-1) > .0001 {
				return Decision{}, false
			}
			for _, p := range row {
				if math.IsNaN(p) || p < 0 || p > 1 {
					return Decision{}, false
				}
			}
			confidence, partial = row[2], row[1]
		} else if x[2] == 1 && x[5] == 1 && x[9] == 0 {
			confidence = 1
		}
		if fullMatch(x) {
			full = append(full, match{item.Name, confidence})
		}
		if x[6] == 1 || x[0] >= .5 && x[1] >= .5 {
			suggestions = append(suggestions, match{item.Name, 2*x[7]*x[6] + confidence + partial + .25*x[1] + .1*x[3]})
		}
	}
	if len(full) == 1 && full[0].score >= .85 {
		return Decision{Name: full[0].name}, true
	}
	sort.SliceStable(suggestions, func(i, j int) bool { return suggestions[i].score > suggestions[j].score })
	var d Decision
	for _, item := range suggestions[:min(len(suggestions), 5)] {
		d.Options = append(d.Options, item.name)
	}
	return d, true
}
