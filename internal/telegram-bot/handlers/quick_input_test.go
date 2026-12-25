package handlers

import (
	"slices"
	"testing"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/dto"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/state"
	tele "gopkg.in/telebot.v3"
)

func TestParseQuickInput(t *testing.T) {
	tests := []struct {
		input string
		kind  quickInputKind
		value string
	}{
		{input: "08.01.2002", kind: quickInputDate, value: "08.01.2002"},
		{input: "01.10.02", kind: quickInputDate, value: "01.10.02"},
		{input: "Понедельник", kind: quickInputWeekday, value: "1"},
		{input: "пн", kind: quickInputWeekday, value: "1"},
		{input: "-7", kind: quickInputOffset, value: "-7"},
		{input: "-2", kind: quickInputOffset, value: "-2"},
		{input: "0", kind: quickInputOffset, value: "0"},
		{input: "2", kind: quickInputOffset, value: "2"},
		{input: "7", kind: quickInputOffset, value: "7"},
		{input: "4-185", kind: quickInputGroup, value: "4-185"},
		{input: "4/185", kind: quickInputGroup, value: "4/185"},
		{input: `4\185`, kind: quickInputGroup, value: `4\185`},
		{input: "4 185", kind: quickInputGroup, value: "4 185"},
		{input: "4–185", kind: quickInputGroup, value: "4–185"},
		{input: "4—185", kind: quickInputGroup, value: "4—185"},
		{input: "4 курс 185 группа", kind: quickInputGroup, value: "4 курс 185 группа"},
		{input: "ИГЭУ 1-ЭЭ-В", kind: quickInputGroup, value: "ИГЭУ 1-ЭЭ-В"},
		{input: "Константинов Е.С.", kind: quickInputTeacher, value: "Константинов Е.С."},
		{input: "Константинов", kind: quickInputTeacher, value: "Константинов"},
		{input: "Поиск Конст", kind: quickInputTeacher, value: "Конст"},
		{input: "Сегодня", kind: quickInputOffset, value: "0"},
		{input: "Завтра", kind: quickInputOffset, value: "1"},
		{input: "Неделя", kind: quickInputPeriod, value: "7"},
		{input: "Две недели", kind: quickInputPeriod, value: "14"},
	}
	for _, test := range tests {
		t.Run(test.input, func(t *testing.T) {
			result := parseQuickInput(test.input)
			if result.kind != test.kind || result.value != test.value {
				t.Fatalf("parseQuickInput(%q) = %#v, want kind=%q value=%q", test.input, result, test.kind, test.value)
			}
		})
	}
}

func TestParseQuickInputRejectsAmbiguousText(t *testing.T) {
	for _, input := range []string{"-8", "8", "таймер 04:19", "Поиск", "обычный текст с лишними словами", ""} {
		if result := parseQuickInput(input); result.kind != quickInputNone {
			t.Fatalf("parseQuickInput(%q) = %#v, want no command", input, result)
		}
	}
}

func TestQuickGroupSeparatorsResolveToSameName(t *testing.T) {
	for _, input := range []string{"4-185", "4/185", `4\185`, "4 185", "4–185", "4—185", "4 курс 185 группа"} {
		variants := searchtext.GroupQueryVariants(input)
		if !slices.Contains(variants, "4/185") || !slices.Contains(variants, "4-185") {
			t.Fatalf("searchtext.GroupQueryVariants(%q) = %#v, want slash and dash variants", input, variants)
		}
	}
}

func TestQuickGroupUsesRestoredPrimaryUniversity(t *testing.T) {
	tests := []struct {
		name         string
		input        string
		groups       []domain.Group
		universities map[string]domain.University
		wantGroup    string
	}{
		{
			name:  "same university",
			input: "NEW-1",
			groups: []domain.Group{
				{ID: "old", Name: "OLD-1", UniversityID: "isuct", IsActive: true},
				{ID: "new", Name: "NEW-1", UniversityID: "isuct", IsActive: true},
			},
			universities: map[string]domain.University{"isuct": {ID: "isuct", Name: "ИГХТУ", IsActive: true}},
			wantGroup:    "new",
		},
		{
			name:  "other university",
			input: "NEW-1",
			groups: []domain.Group{
				{ID: "old", Name: "OLD-1", UniversityID: "isuct", IsActive: true},
				{ID: "new", Name: "NEW-1", UniversityID: "ispu", IsActive: true},
			},
			universities: map[string]domain.University{
				"isuct": {ID: "isuct", Name: "ИГХТУ", IsActive: true},
				"ispu":  {ID: "ispu", Name: "ИГЭУ", IsActive: true},
			},
		},
		{
			name:  "separator normalization",
			input: "4 185",
			groups: []domain.Group{
				{ID: "old", Name: "OLD-1", UniversityID: "isuct", IsActive: true},
				{ID: "new", Name: "4-185", UniversityID: "isuct", IsActive: true},
			},
			universities: map[string]domain.University{"isuct": {ID: "isuct", Name: "ИГХТУ", IsActive: true}},
			wantGroup:    "new",
		},
		{
			name:  "recover from inactive group",
			input: "NEW-1",
			groups: []domain.Group{
				{ID: "old", Name: "OLD-1", UniversityID: "isuct", IsActive: false},
				{ID: "new", Name: "NEW-1", UniversityID: "isuct", IsActive: true},
			},
			universities: map[string]domain.University{"isuct": {ID: "isuct", Name: "ИГХТУ", IsActive: true}},
			wantGroup:    "new",
		},
		{
			name:  "qualified other university",
			input: "ИГЭУ NEW-1",
			groups: []domain.Group{
				{ID: "old", Name: "OLD-1", UniversityID: "isuct", IsActive: true},
				{ID: "new", Name: "NEW-1", UniversityID: "ispu", IsActive: true},
			},
			universities: map[string]domain.University{
				"isuct": {ID: "isuct", Name: "ИГХТУ", IsActive: true},
				"ispu":  {ID: "ispu", Name: "ИГЭУ", IsActive: true},
			},
			wantGroup: "new",
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			subscriptions := &subscriptionScenarioService{}
			schedule := &scheduleScenarioService{}
			handler := &Handler{
				StateManager:        state.NewManager(),
				UserService:         &navigationUserService{user: domain.User{ID: "42", DefaultGroupID: "old"}},
				GroupService:        &inputScenarioGroups{groups: test.groups},
				UniversityService:   &navigationUniversityService{universities: test.universities},
				SubscriptionService: subscriptions,
				ScheduleService:     schedule,
			}
			scenario := newTelegramScenario(t)
			context := scenario.bot.NewContext(tele.Update{Message: &tele.Message{
				Text: test.input, Sender: &tele.User{ID: 42}, Chat: &tele.Chat{ID: 42, Type: tele.ChatPrivate},
			}})
			if err := handler.HandleTextInput(context); err != nil {
				t.Fatal(err)
			}
			if subscriptions.defaultGroup != "" || len(subscriptions.subscribed) != 0 || handler.StateManager.Get(42).GroupID != "old" {
				t.Fatal("view changed profile")
			}
			if test.wantGroup == "" {
				if len(schedule.queries) != 0 {
					t.Fatal(schedule.queries)
				}
				return
			}
			if len(schedule.queries) != 1 || schedule.queries[0].group != test.wantGroup {
				t.Fatal(schedule.queries)
			}
			scenario.requireActions(t, "quick_group", "schedule_date")
			primary := scenario.button(t, "Сделать основной")
			scenario.callback(t, handler.HandleQuickGroup, primary, false)
			if subscriptions.defaultGroup != "" {
				t.Fatal("changed group before confirmation")
			}
			save := scenario.button(t, "Подтвердить")
			scenario.callback(t, handler.HandleQuickGroup, save, false)
			if subscriptions.defaultGroup != test.wantGroup {
				t.Fatalf("selected group=%q, want %q", subscriptions.defaultGroup, test.wantGroup)
			}
			subscriptions.defaultGroup = ""
			scenario.callback(t, handler.HandleQuickGroup, save, false)
			if subscriptions.defaultGroup != "" {
				t.Fatal("replayed confirmation")
			}
		})
	}
}

func TestQuickGroupActions(t *testing.T) {
	for _, action := range []string{"subscribe", "cancel", "stale", "hidden", "role", "forged", "teacher"} {
		t.Run(action, func(t *testing.T) {
			subscriptions := &subscriptionScenarioService{}
			schedule := &scheduleScenarioService{empty: true}
			user := &navigationUserService{user: domain.User{ID: "42", Role: domain.RoleStudent, DefaultGroupID: "old", DailyEnabled: true, DailyTime: "08:10"}}
			groups := &inputScenarioGroups{groups: []domain.Group{
				{ID: "old", Name: "4/147", UniversityID: "chem", IsActive: true},
				{ID: "new", Name: "4/148", UniversityID: "chem", IsActive: true},
			}}
			handler := &Handler{StateManager: state.NewManager(), UserService: user, GroupService: groups, ScheduleService: schedule, SubscriptionService: subscriptions,
				UniversityService: &navigationUniversityService{universities: map[string]domain.University{"chem": {ID: "chem", Name: "Хим", Timezone: "Europe/Moscow", IsActive: true}}}}
			scenario := newTelegramScenario(t)
			if action == "teacher" {
				current := &dto.UserState{Step: "done", UniversityID: "chem", Role: domain.RoleTeacher}
				if err := handler.showGroupSearch(t.Context(), roleTestContext(scenario, "4/148"), current, "4/148", &assistant.DayQuery{}); err != nil {
					t.Fatal(err)
				}
				if handler.StateManager.Get(42).GroupPreview.GroupID != "" {
					t.Fatal("teacher offered subscription")
				}
				scenario.requireActions(t, "schedule_date")
				return
			}
			if err := handler.HandleTextInput(roleTestContext(scenario, "4/148")); err != nil {
				t.Fatal(err)
			}
			subscribe := scenario.button(t, "Подписаться")
			primary := scenario.button(t, "Сделать основной")
			switch action {
			case "subscribe":
				scenario.callback(t, handler.HandleQuickGroup, subscribe, false)
				scenario.callback(t, handler.HandleQuickGroup, subscribe, false)
				if !slices.Equal(subscriptions.subscribed, []string{"new"}) {
					t.Fatal(subscriptions.subscribed)
				}
			case "forged":
				scenario.callback(t, handler.HandleQuickGroup, "save|"+handler.StateManager.Get(42).FlowNonce, false)
			default:
				scenario.callback(t, handler.HandleQuickGroup, primary, false)
				save := scenario.button(t, "Подтвердить")
				switch action {
				case "cancel":
					scenario.callback(t, handler.HandleQuickGroup, scenario.button(t, "Отмена"), false)
				case "stale":
					if err := handler.HandleTextInput(roleTestContext(scenario, "4/148")); err != nil {
						t.Fatal(err)
					}
				case "role":
					user.user.Role = domain.RoleTeacher
				case "hidden":
					groups.groups[1].IsActive = false
				}
				scenario.callback(t, handler.HandleQuickGroup, save, false)
			}
			if subscriptions.defaultGroup != "" || (action != "subscribe" && len(subscriptions.subscribed) != 0) || !user.user.DailyEnabled || user.user.DailyTime != "08:10" {
				t.Fatal("unexpected profile change")
			}
		})
	}
}
