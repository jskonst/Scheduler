package discipline

import (
	"strings"
	"testing"
)

func TestSubjectBeforeConversationalRequest(t *testing.T) {
	for _, tc := range []struct{ text, hint, want string }{
		{"Занятия по химии, сможете проверить?", "химии сможете", "химии"},
		{"Сколько по термеху можешь посмотреть?", "термеху", "термеху"},
		{"Что по безопасности труда, подскажешь?", "безопасности", "безопасности труда"},
		{"Сколько по методам и средствам защиты, посчитаешь?", "методам и средствам защиты", "методам и средствам защиты"},
	} {
		if got := Hint(tc.text); got != tc.want {
			t.Errorf("hint %q: %q, want %q", tc.text, got, tc.want)
		}
		if got := strings.Join(phrase(tc.text, tc.hint), " "); got != tc.want {
			t.Errorf("phrase %q: %q, want %q", tc.text, got, tc.want)
		}
	}
}
