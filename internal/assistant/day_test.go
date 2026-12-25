package assistant

import (
	"context"
	"testing"
)

type stubParser struct{ result Analysis }

func (s stubParser) Parse(context.Context, Request) (Analysis, error) { return s.result, nil }

func TestRecognizeDayRequiresUnambiguousSchedule(t *testing.T) {
	for _, test := range []struct {
		text, intent string
		fields       []string
		want         DayQuery
		valid        bool
	}{
		{"посмотри 4/148 завтра", "schedule", []string{"group", "4/148", "date", "завтра"}, DayQuery{Group: "4/148", Offset: 1}, true},
		{"что на послезавтра", "schedule", []string{"date", "на послезавтра"}, DayQuery{Group: "", Offset: 2}, true},
		{"переведи на 4/148", "change_group", []string{"group", "4/148"}, DayQuery{}, false},
		{"пары 4/148 в пятницу", "schedule", []string{"group", "4/148", "date", "в пятницу"}, DayQuery{}, false},
		{"пары 4/148 завтра", "schedule", []string{"group", "4/148"}, DayQuery{}, false},
		{"пары 4/148 завтра", "schedule", []string{"date", "завтра"}, DayQuery{}, false},
		{"пары 4/148 и 4/147", "schedule", []string{"group", "4/148", "group", "4/147"}, DayQuery{}, false},
		{"пары в 305 завтра", "schedule", []string{"room", "305", "date", "завтра"}, DayQuery{}, false},
		{"/today 4/148", "schedule", []string{"group", "4/148"}, DayQuery{}, false},
	} {
		parsed := analysis(phrase(test.text, test.intent, test.fields...))
		got, ok := RecognizeDay(t.Context(), stubParser{parsed}, test.text)
		if ok != test.valid || got != test.want {
			t.Errorf("%q => %+v, %v", test.text, got, ok)
		}
		parsed.Confidence = .35
		if _, ok := RecognizeDay(t.Context(), stubParser{parsed}, test.text); ok {
			t.Errorf("accepted uncertain %q", test.text)
		}
	}
}
