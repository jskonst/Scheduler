package handlers

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/state"
)

type scheduleParser struct {
	calls   int
	history *assistant.History
}

func (s *scheduleParser) Parse(_ context.Context, request assistant.Request) (assistant.Analysis, error) {
	s.calls++
	s.history = request.History
	if request.Text == "12 или 30 минут?" {
		return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .99, Question: "lunch", QuestionConfidence: .99, Relation: "carry", Conflict: "ask_minutes",
			Actions: []assistant.Action{{Intent: "schedule", End: len([]rune(request.Text)), Slots: []assistant.Slot{{Name: "minutes", Start: 0, End: 2}, {Name: "minutes", Start: 7, End: 9}}}}}, nil
	}
	if request.Text == "верни прежний расчёт обеда" {
		return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .99, Question: "lunch", QuestionConfidence: .98, Relation: "recall", Reference: 4,
			Actions: []assistant.Action{{Intent: "schedule", End: len([]rune(request.Text))}}}, nil
	}
	if request.Text == "что насчёт числа занятий?" {
		return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .98, Question: "count", QuestionConfidence: .96, Relation: "follow",
			Actions: []assistant.Action{{Intent: "schedule", End: len([]rune(request.Text))}}}, nil
	}
	if request.Text == "успею пообедать завтра?" {
		end := len([]rune(request.Text))
		return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .95, Question: "lunch", QuestionConfidence: .99, Actions: []assistant.Action{
			{Intent: "schedule", End: end, Slots: []assistant.Slot{{Name: "date", Start: end - 7, End: end - 1}}},
		}}, nil
	}
	if request.Text == "а у них сегодня?" {
		return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .95, Actions: []assistant.Action{
			{Intent: "schedule", End: len([]rune(request.Text)), Slots: []assistant.Slot{{Name: "date", Start: 8, End: 15}}},
		}}, nil
	}
	if request.Text == "а у меня?" {
		return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .95, Actions: []assistant.Action{
			{Intent: "schedule", End: len([]rune(request.Text))},
		}}, nil
	}
	if request.Text != "📅 покажи 4/148 на завтра" || request.Context != "free" {
		return assistant.Analysis{}, assistant.ErrUnavailable
	}
	return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .9, Actions: []assistant.Action{
		{Intent: "schedule", End: 24, Slots: []assistant.Slot{
			{Name: "group", Start: 9, End: 14}, {Name: "date", Start: 15, End: 24},
		}},
	}}, nil
}

func TestAssistantGroupPreview(t *testing.T) {
	parser := &scheduleParser{}
	profile := &navigationUserService{user: domain.User{ID: "42", DefaultGroupID: "old", Role: domain.RoleStudent, DailyEnabled: true, DailyTime: "08:00"}}
	schedule := &scheduleScenarioService{}
	subscriptions := &subscriptionScenarioService{}
	h := &Handler{Assistant: parser, StateManager: state.NewManager(), UserService: profile, ScheduleService: schedule, SubscriptionService: subscriptions,
		GroupService:      &inputScenarioGroups{groups: []domain.Group{{ID: "old", UniversityID: "chem", Name: "4/147", IsActive: true}, {ID: "new", UniversityID: "chem", Name: "4/148", IsActive: true}}},
		UniversityService: &navigationUniversityService{universities: map[string]domain.University{"chem": {ID: "chem", Name: "Хим", Timezone: "Asia/Tokyo", IsActive: true}}},
	}
	scenario := newTelegramScenario(t)
	zone, err := time.LoadLocation("Asia/Tokyo")
	if err != nil {
		t.Fatal(err)
	}
	before := time.Now().In(zone).AddDate(0, 0, 1).Format(time.DateOnly)
	if err = h.HandleTextInput(roleTestContext(scenario, "📅 покажи 4/148 на завтра")); err != nil {
		t.Fatal(err)
	}
	if len(schedule.queries) != 1 || schedule.queries[0].group != "new" {
		t.Fatalf("queries %+v", schedule.queries)
	}
	day := schedule.queries[0].from.Format(time.DateOnly)
	if day != before && day != time.Now().In(zone).AddDate(0, 0, 1).Format(time.DateOnly) {
		t.Fatalf("wrong date %s", day)
	}
	scenario.callback(t, h.HandleScheduleDateSelect, scenario.button(t, "Подробнее"), false)
	if len(schedule.queries) != 2 || schedule.queries[1].group != "new" || schedule.queries[1].from.Format(time.DateOnly) != day {
		t.Fatal(schedule.queries)
	}
	if err = h.HandleTextInput(roleTestContext(scenario, "4/148")); err != nil {
		t.Fatal(err)
	}
	if parser.calls != 1 || subscriptions.defaultGroup != "" || len(subscriptions.subscribed) != 0 || h.StateManager.Get(42).GroupID != "old" {
		t.Fatal("preview changed profile or intercepted shortcut")
	}
	for _, turn := range []struct{ text, group string }{
		{"а у них сегодня?", "new"},
		{"а у меня?", "old"},
	} {
		count := len(schedule.queries)
		if err = h.HandleTextInput(roleTestContext(scenario, turn.text)); err != nil {
			t.Fatal(err)
		}
		if len(schedule.queries) != count+1 || schedule.queries[count].group != turn.group {
			t.Fatalf("%q: queries %+v", turn.text, schedule.queries)
		}
	}
	calls := parser.calls
	for _, turn := range []struct{ text, want, pending string }{
		{"успею пообедать завтра?", "Сколько минут", "minutes"},
		{"12", "на 12 мин хватит", ""},
		{"а если 20 минут?", "не хватит", ""},
	} {
		if err = h.HandleTextInput(roleTestContext(scenario, turn.text)); err != nil {
			t.Fatal(err)
		}
		scenario.mu.Lock()
		response := scenario.text
		scenario.mu.Unlock()
		last := h.StateManager.Get(42).LastDay
		if !strings.Contains(response, turn.want) || !strings.Contains(response, "09:35–09:50") || last.Pending != turn.pending || last.Question.Kind != "lunch" {
			t.Fatalf("%q => %q, %+v", turn.text, response, last)
		}
		scenario.button(t, "Расписание на день")
	}
	if parser.calls != calls+1 {
		t.Fatal("short answers should use the pending question")
	}
	if err = h.HandleTextInput(roleTestContext(scenario, "что насчёт числа занятий?")); err != nil {
		t.Fatal(err)
	}
	last := h.StateManager.Get(42).LastDay
	if parser.history == nil || parser.history.Last != "lunch" || parser.history.Previous != "lunch" || !parser.history.Duration ||
		last.Question.Kind != "count" || last.Previous != "lunch" || last.Date != schedule.queries[len(schedule.queries)-2].from.Format(time.DateOnly) {
		t.Fatal(parser.history, last)
	}
	for _, input := range []string{"сегодня", "4/148", "верни прежний расчёт обеда"} {
		if err = h.HandleTextInput(roleTestContext(scenario, input)); err != nil {
			t.Fatal(err)
		}
	}
	recalled := h.StateManager.Get(42).LastDay
	if recalled.Question.Kind != "lunch" || recalled.Question.Minutes != 20 || recalled.Group != "" || recalled.Date != last.Date || len(parser.history.Topics) < 4 {
		t.Fatal(recalled, parser.history)
	}
	count := len(schedule.queries)
	if err = h.HandleTextInput(roleTestContext(scenario, "12 или 30 минут?")); err != nil {
		t.Fatal(err)
	}
	scenario.mu.Lock()
	prompt := scenario.text
	scenario.mu.Unlock()
	if len(schedule.queries) != count || !strings.Contains(prompt, "2. 30 мин") || h.StateManager.Get(42).LastDay.Question.Minutes != 20 {
		t.Fatal(prompt)
	}
	if err = h.HandleTextInput(roleTestContext(scenario, "2")); err != nil {
		t.Fatal(err)
	}
	chosen := h.StateManager.Get(42).LastDay
	if chosen.Question.Kind != "lunch" || chosen.Question.Minutes != 30 || chosen.Date != recalled.Date {
		t.Fatal(chosen)
	}
	if subscriptions.defaultGroup != "" || len(subscriptions.subscribed) != 0 || h.StateManager.Get(42).GroupID != "old" {
		t.Fatal("conversation changed the saved group")
	}
}
