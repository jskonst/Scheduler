package assistant

import (
	"testing"
	"time"
)

func TestDayConversation(t *testing.T) {
	now := time.Date(2026, 12, 21, 23, 59, 0, 0, time.FixedZone("MSK", 3*3600))
	memory := RememberDay("4/148", now.AddDate(0, 0, 2), now)
	for _, test := range []struct {
		text  string
		slots []string
		age   time.Duration
		want  DayQuery
		ok    bool
	}{
		{"а завтра?", []string{"date", "завтра"}, time.Minute, DayQuery{Group: "4/148", Offset: 1}, true},
		{"а у них в пятницу?", []string{"date", "в пятницу"}, 0, DayQuery{Group: "4/148", Offset: 4}, true},
		{"и на понедельник", []string{"date", "на понедельник"}, time.Minute, DayQuery{Group: "4/148", Offset: 6}, true},
		{"а у меня?", nil, 0, DayQuery{Group: "", Offset: 2}, true},
		{"а у нас сегодня", []string{"date", "сегодня"}, 0, DayQuery{}, true},
		{"а у 4/149?", []string{"group", "4/149"}, time.Minute, DayQuery{Group: "4/149", Offset: 1}, true},
		{"покажи 4/149", []string{"group", "4/149"}, 0, DayQuery{Group: "4/149", Offset: 0}, true},
		{"что у меня завтра", []string{"date", "завтра"}, 0, DayQuery{Group: "", Offset: 1}, true},
		{"а на тот же день у 4/149", []string{"group", "4/149"}, conversationTTL, DayQuery{}, false},
		{"а у них сегодня?", []string{"date", "сегодня"}, conversationTTL, DayQuery{}, false},
		{"а у них в среду", []string{"date", "в среду"}, -time.Second, DayQuery{}, false},
		{"а завтра?", []string{"date", "завтра"}, conversationTTL, DayQuery{Group: "", Offset: 1}, true},
		{"а у меня?", nil, conversationTTL, DayQuery{}, false},
		{"а там на следующей неделе", []string{"date", "на следующей неделе"}, 0, DayQuery{}, false},
		{"а сегодня и завтра", []string{"date", "завтра"}, 0, DayQuery{}, false},
		{"а у них в среду или в пятницу", []string{"date", "в пятницу"}, 0, DayQuery{}, false},
		{"а у 4/149 и 4/150", []string{"group", "4/149"}, 0, DayQuery{}, false},
	} {
		t.Run(test.text, func(t *testing.T) {
			parser := stubParser{analysis(phrase(test.text, "schedule", test.slots...))}
			req, ok := ParseDay(t.Context(), parser, test.text)
			var got DayQuery
			if ok {
				got, ok = req.Resolve(now.Add(test.age), memory)
			}
			if got != test.want || ok != test.ok {
				t.Errorf("got %+v, %v, want %+v, %v", got, ok, test.want, test.ok)
			}
		})
	}
}
