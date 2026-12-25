package searchtext

import (
	"regexp"
	"slices"
	"strings"
	"unicode"
)

var groupPattern = regexp.MustCompile(`^[\p{L}\p{N}/\\№_. –—-]+$`)

func LooksLikeGroup(value string) bool {
	return len([]rune(value)) <= 80 && strings.IndexFunc(value, func(r rune) bool { return r >= '0' && r <= '9' }) >= 0 &&
		strings.IndexFunc(value, func(r rune) bool { return unicode.IsLetter(r) || strings.ContainsRune("/\\-–— _.", r) }) >= 0 &&
		groupPattern.MatchString(value)
}

func GroupQueryVariants(query string) []string {
	query = Normalize(query)
	variants := []string{query}
	parts := strings.FieldsFunc(query, func(r rune) bool {
		return unicode.IsSpace(r) || r == '/' || r == '\\' || r == '-' || r == '–' || r == '—'
	})
	parts = slices.DeleteFunc(parts, func(part string) bool {
		return slices.Contains([]string{"курс", "курса", "группа", "группы", "гр", "гр."}, part)
	})
	if len(parts) < 2 {
		return variants
	}
	separators := []string{"-"}
	if len(parts) == 2 && digitsOnly(parts[0]) && digitsOnly(parts[1]) {
		separators = []string{"/", "-"}
	}
	for _, separator := range separators {
		canonical := strings.Join(parts, separator)
		if !slices.ContainsFunc(variants, func(variant string) bool { return strings.EqualFold(variant, canonical) }) {
			variants = append(variants, canonical)
		}
	}
	return variants
}

func digitsOnly(value string) bool {
	return value != "" && strings.IndexFunc(value, func(r rune) bool { return r < '0' || r > '9' }) == -1
}
