package assistant

import "testing"

func TestSelectiveHistorySources(t *testing.T) {
	now := dialogueClock()
	m := RememberDay("3/102", now, now)
	m.Question = Question{Kind: "gaps", Minutes: 45}
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 1)}, "3/103", Question{Kind: "count", Subject: "алгебре"}, now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 3)}, "3/103", Question{Kind: "count", Subject: "физике"}, now)
	m = m.Continue(Answer{Date: now.AddDate(0, 0, 3)}, "3/104", Question{Kind: "count", Subject: "физике"}, now)
	cases := []struct {
		request DayRequest
		want    DayQuery
	}{
		{DayRequest{tracking: &Tracking{"back", "back", "back"}, ellipsis: true}, DayQuery{Group: "3/103", Offset: 1, Question: Question{Kind: "count", Subject: "алгебре"}}},
		{DayRequest{tracking: &Tracking{"initial", "keep", "initial"}, ellipsis: true}, DayQuery{Group: "3/102", Offset: 3, Question: Question{Kind: "count", Subject: "алгебре"}}},
		{DayRequest{tracking: &Tracking{"keep", "initial", "keep"}, ellipsis: true}, DayQuery{Group: "3/104", Question: Question{Kind: "count", Subject: "физике"}}},
		{DayRequest{tracking: &Tracking{"keep", "keep", "reset"}, question: Question{Kind: "gaps"}, topicReference: 4}, DayQuery{Group: "3/104", Offset: 3, Question: Question{Kind: "gaps", Minutes: 45}}},
		{DayRequest{tracking: &Tracking{"before", "keep", "keep"}, group: "3/104", ellipsis: true}, DayQuery{Group: "3/103", Offset: 3, Question: Question{Kind: "count", Subject: "физике"}}},
		{DayRequest{tracking: &Tracking{"keep", "before", "keep"}, date: "четверга", ellipsis: true}, DayQuery{Group: "3/104", Offset: 1, Question: Question{Kind: "count", Subject: "физике"}}},
	}
	for i, test := range cases {
		if got, ok := test.request.Resolve(now, m); !ok || got != test.want {
			t.Fatalf("case %d: %+v", i, got)
		}
		if _, ok := test.request.Resolve(now.Add(conversationTTL), m); ok {
			t.Fatalf("expired memory %d", i)
		}
	}
	for _, req := range []DayRequest{
		{tracking: &Tracking{"keep", "before", "keep"}, date: "среды", ellipsis: true},
		{tracking: &Tracking{"before", "keep", "keep"}, group: "3/102", ellipsis: true},
		{tracking: &Tracking{"keep", "keep", "keep"}, question: Question{Kind: "last"}, topicReference: 3},
		{tracking: &Tracking{"keep", "keep", "keep"}, topicReference: 10},
	} {
		if got, ok := req.Resolve(now, m); ok || got.Pending != "history" {
			t.Fatal(got)
		}
	}
}

func TestSelectiveAnchorContract(t *testing.T) {
	text := "верни группу до 3/712"
	a := analysis(phrase(text, "schedule", "group", "3/712"))
	a.Question, a.QuestionConfidence, a.Relation, a.Transition = "day", .98, "carry", "partial"
	a.Tracking = &Tracking{"before", "keep", "keep"}
	if !a.valid([]rune(text)) {
		t.Fatal(a)
	}
	a.TopicReference = 2
	if a.valid([]rune(text)) {
		t.Fatal("mixed references")
	}
	a.TopicReference = 0
	a.Actions[0].Slots = nil
	if a.valid([]rune(text)) {
		t.Fatal("missing anchor")
	}
}
