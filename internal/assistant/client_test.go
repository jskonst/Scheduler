package assistant

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
)

func TestParse(t *testing.T) {
	input := Request{Text: "📅 4/148", Context: "free"}
	response := Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .85, Actions: []Action{{Intent: "schedule", Start: 0, End: 7, Slots: []Slot{{"group", 2, 7}}}}}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		if r.Method != "POST" || r.URL.Path != "/v1/parse" || string(body) != `{"text":"📅 4/148","context":"free"}` {
			t.Errorf("unexpected request %q", body)
		}
		_ = json.NewEncoder(w).Encode(response)
	}))
	defer server.Close()
	c := NewClient(uint16(server.Listener.Addr().(*net.TCPAddr).Port))
	result, err := c.Parse(t.Context(), input)
	if err != nil || !result.valid([]rune(input.Text)) {
		t.Fatal(result, err)
	}
	for _, bad := range []Request{{}, {Text: " "}, {Text: "x", Context: "admin"}, {Text: strings.Repeat("я", 1025)}, {Text: string([]byte{0xff})}} {
		if _, err := c.Parse(t.Context(), bad); !errors.Is(err, ErrInvalid) {
			t.Error(err)
		}
	}
	server.Close()
	if _, err := c.Parse(t.Context(), input); !errors.Is(err, ErrUnavailable) {
		t.Error(err)
	}
}

func TestProtocolFailsClosed(t *testing.T) {
	text := []rune("не меняй на 4/148")
	good := Action{Intent: "change_group", Start: 0, End: len(text), Slots: []Slot{{"group", 12, 17}}}
	for _, a := range []Action{
		{Intent: "delete_users", End: len(text)},
		{Intent: "schedule", Start: 3, End: len(text)},
		{Intent: "schedule", End: len(text) - 1},
		{Intent: "schedule", End: len(text) + 1},
		{Intent: "schedule", End: len(text), Slots: []Slot{{"room", -1, 3}}},
		{Intent: "schedule", End: len(text), Slots: []Slot{{"group", 12, 18}}},
		{Intent: "schedule", End: len(text), Slots: []Slot{{"role", 0, 2}, {"room", 1, 5}}},
		{Intent: "schedule", End: len(text), Slots: []Slot{{"admin", 0, 2}}},
	} {
		r := analysis(a)
		if r.valid(text) {
			t.Errorf("accepted %+v", a)
		}
	}
	for _, mutate := range []func(*Analysis){
		func(a *Analysis) { a.Version = "test" },
		func(a *Analysis) { a.Schema++ },
		func(a *Analysis) { a.Question = "select" },
		func(a *Analysis) { a.QuestionConfidence = .8 },
		func(a *Analysis) { a.Question = "current" },
		func(a *Analysis) { a.Question = "day"; a.Actions[0].Intent = "schedule"; a.QuestionConfidence = 1.1 },
		func(a *Analysis) { a.Confidence = 1.1 },
		func(a *Analysis) { a.Actions = append(a.Actions, good) },
	} {
		r := analysis(good)
		mutate(&r)
		if r.valid(text) {
			t.Errorf("accepted %+v", r)
		}
	}
}

func TestParseFailureAndRecovery(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var input Request
		_ = json.NewDecoder(r.Body).Decode(&input)
		switch input.Text {
		case "таймаут":
			<-r.Context().Done()
		case "редирект":
			http.Redirect(w, r, "/other", http.StatusTemporaryRedirect)
		case "сбой":
			w.WriteHeader(503)
		case "размер":
			_, _ = io.WriteString(w, strings.Repeat(" ", 33000))
		case "формат":
			_, _ = io.WriteString(w, "{}{}")
		default:
			_ = json.NewEncoder(w).Encode(analysis(Action{Intent: "schedule", End: len([]rune(input.Text))}))
		}
	}))
	defer server.Close()
	c := NewClient(uint16(server.Listener.Addr().(*net.TCPAddr).Port))
	for _, test := range []struct {
		text string
		want error
	}{
		{"таймаут", ErrUnavailable}, {"редирект", ErrUnavailable}, {"сбой", ErrUnavailable}, {"размер", ErrProtocol}, {"формат", ErrProtocol}, {"сегодня", nil},
	} {
		ctx, cancel := context.WithTimeout(t.Context(), 200*time.Millisecond)
		_, err := c.Parse(ctx, Request{Text: test.text})
		cancel()
		if !errors.Is(err, test.want) {
			t.Errorf("%s: %v", test.text, err)
		}
	}
}

func TestLocalModel(t *testing.T) {
	path := os.Getenv("SCHEDULER_AI_TEST_MODEL")
	if path == "" {
		t.Skip("set SCHEDULER_AI_TEST_MODEL to a trained checkpoint relative to the project root")
	}
	timeout := 30 * time.Second
	if os.Getenv("SCHEDULER_AI_DIALOG_REPORT") != "" {
		timeout = 2 * time.Minute
	}
	if os.Getenv("SCHEDULER_AI_REPLAY") != "" || os.Getenv("SCHEDULER_AI_CATALOG") != "" {
		timeout = 5 * time.Minute
	}
	ctx, cancel := context.WithTimeout(t.Context(), timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, "python", "-m", "ai.server", "--model", path, "--port", "0")
	cmd.Dir = "../.."
	cmd.Stderr = os.Stderr
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() { cancel(); _ = cmd.Wait() }()
	line, err := bufio.NewReader(stdout).ReadString('\n')
	if err != nil {
		t.Fatal(err)
	}
	var port uint16
	if _, err = fmt.Sscanf(line, "http://127.0.0.1:%d", &port); err != nil || port == 0 {
		t.Fatal(line, err)
	}
	client := NewClient(port)
	health, err := client.http.Get(fmt.Sprintf("http://127.0.0.1:%d/healthz", port))
	if err != nil {
		t.Fatal(err)
	}
	var status struct{ Version string }
	err = json.NewDecoder(health.Body).Decode(&status)
	health.Body.Close()
	if err != nil || health.StatusCode != http.StatusOK || len(status.Version) != 64 {
		t.Fatal(health.StatusCode, status, err)
	}
	t.Run("catalog_snapshot", func(t *testing.T) { checkSnapshot(t, client, status.Version) })
	t.Run("dialogue_score", func(t *testing.T) { reportDialogues(t, client, status.Version) })
	t.Run("conversation", func(t *testing.T) {
		now := time.Date(2026, 12, 21, 12, 0, 0, 0, time.UTC)
		var previous DayMemory
		for _, turn := range []struct {
			text string
			want DayQuery
		}{
			{"покажи 4/148 на завтра", DayQuery{Group: "4/148", Offset: 1}},
			{"А на пятницу?", DayQuery{Group: "4/148", Offset: 4}},
			{"а у 4/147?", DayQuery{Group: "4/147", Offset: 4}},
			{"а у меня?", DayQuery{Group: "", Offset: 4}},
		} {
			request, ok := ParseDay(ctx, client, turn.text)
			if !ok {
				t.Fatalf("unrecognized: %s", turn.text)
			}
			got, ok := request.Resolve(now, previous)
			if !ok || got != turn.want {
				t.Fatalf("%q: got %+v, want %+v", turn.text, got, turn.want)
			}
			previous = RememberDay(got.Group, now.AddDate(0, 0, got.Offset), now)
			now = now.Add(30 * time.Second)
		}
	})
	t.Run("answers", func(t *testing.T) {
		probe, err := client.Parse(ctx, Request{Text: "покажи 4/148 на завтра"})
		if err != nil {
			t.Fatal(err)
		}
		if probe.Question == "" {
			t.Skip("legacy model without question classification")
		}
		now := time.Date(2026, 12, 21, 9, 50, 0, 0, time.FixedZone("MSK", 3*3600))
		days := map[time.Time][]domain.Lesson{
			helpers.NormalizeDate(now): {
				{TimeStart: "08:00", TimeEnd: "09:30", Subject: "Анализ"},
				{TimeStart: "10:30", TimeEnd: "12:00", Subject: "Физика"},
			},
			helpers.NormalizeDate(now.AddDate(0, 0, 1)): {
				{TimeStart: "10:00", TimeEnd: "11:30", Subject: "Геометрия"},
				{TimeStart: "12:00", TimeEnd: "13:30", Subject: "История"},
			},
		}
		var memory DayMemory
		for _, turn := range []struct{ input, want string }{
			{"Успею ли я пообедать между парами?", "Сколько минут"},
			{"35", "09:50–10:30"},
			{"А завтра?", "не хватит"},
			{"а когда первая?", "Геометрия"},
			{"А где она?", "Геометрия"},
			{"а последняя?", "История"},
			{"а сколько?", "Всего пар — 2"},
			{"какая пара сейчас?", "Сейчас занятий нет"},
			{"какая следующая пара?", "Физика"},
		} {
			r, ok := memory.FollowUp(turn.input, now)
			if !ok {
				r, ok = memory.Parse(ctx, client, turn.input, now)
			}
			day, valid := r.Resolve(now, memory)
			if !ok || !valid || day.Group != "" || !day.Question.Specific() {
				t.Fatalf("%q => %+v, parsed=%v resolved=%v", turn.input, day, ok, valid)
			}
			answer := day.Question.Answer(days, now.AddDate(0, 0, day.Offset), now, false)
			if !strings.Contains(answer.Text, turn.want) {
				t.Fatalf("%q => %q, want %q", turn.input, answer.Text, turn.want)
			}
			memory = memory.Continue(answer, day.Group, day.Question, now)
		}
	})
	t.Run("no_change", func(t *testing.T) {
		for _, text := range []string{
			"я проголодался, может закажем еду",
			"оставь старое помещение, на В-708 не меняй",
			"об отмене утреннего расписания пока речи нет",
			"не надо отписывать меня от ежедневных сообщений с занятиями",
			"дай ссылку на беседу нашей группы",
			"не отменяй отправку плана по утрам",
			"не отключайте пожалуйста сообщение с парами каждый день",
			"реши за меня контрольную по высшей математике",
		} {
			input := Request{Text: text}
			parsed, err := client.Parse(ctx, input)
			if err != nil {
				t.Fatal(err)
			}
			preview, err := fixtures().Preview(ctx, input, parsed, "chem", allowed)
			if err != nil || preview.Decision != "clarify" {
				t.Errorf("%q => %+v, %v", text, preview, err)
			}
		}
	})
	day, ok := RecognizeDay(ctx, client, "📅 покажи 4/148 на завтра")
	if !ok || day.Group != "4/148" || day.Offset != 1 {
		t.Fatal(day, ok)
	}
	for _, tc := range []struct {
		text, decision string
		values         []string
	}{
		{"📅 покажи 4/148 на завтра", "view", []string{"group=4/148", "date=на завтра"}},
		{"Я студнт, учусь в химе, моя группа 4/174", "clarify", []string{"role=студнт", "university=химе", "group=4/174"}},
		{"Я преподаватель, Семенов А. В.", "clarify", []string{"role=преподаватель", "teacher=Семенов А. В."}},
		{"Какие пары завтра у 4/148?", "view", []string{"date=завтра", "group=4/148"}},
		{"Переведи меня на 4/148 и присылай в семь утра", "propose", []string{"group=4/148", "time=семь утра"}},
		{"Завтра матан в 305-й, запиши задачи 5 и 6", "propose", []string{"date=Завтра", "subject=матан", "room=305-й", "note=задачи 5 и 6"}},
		{"Не меняй группу, просто покажи 4/148", "view", []string{"group=4/148"}},
		{"Дома решу задачи", "clarify", nil},
	} {
		t.Run(tc.text, func(t *testing.T) {
			input := Request{Text: tc.text}
			parsed, err := client.Parse(ctx, input)
			if err != nil {
				t.Fatal(err)
			}
			if parsed.Version != status.Version {
				t.Fatal("model version changed during test")
			}
			preview, err := fixtures().Preview(ctx, input, parsed, "chem", allowed)
			if err != nil || preview.Decision != tc.decision {
				t.Fatalf("preview %+v; parse %+v; error %v", preview, parsed, err)
			}
			var values []string
			for _, a := range parsed.Actions {
				for _, s := range a.Slots {
					values = append(values, s.Name+"="+string([]rune(tc.text)[s.Start:s.End]))
				}
			}
			if strings.Join(values, "|") != strings.Join(tc.values, "|") {
				t.Errorf("values %v, want %v", values, tc.values)
			}
		})
	}
}

func TestModelHealth(t *testing.T) {
	for _, version := range []string{strings.Repeat("a", 64), "broken"} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Method != "GET" || r.URL.Path != "/healthz" {
				t.Error("wrong endpoint")
			}
			_ = json.NewEncoder(w).Encode(map[string]string{"version": version})
		}))
		client := NewClient(uint16(server.Listener.Addr().(*net.TCPAddr).Port))
		v, err := client.Health(t.Context())
		server.Close()
		if version == "broken" {
			if !errors.Is(err, ErrProtocol) {
				t.Fatal(err)
			}
		} else if err != nil || v != version {
			t.Fatal(v, err)
		}
	}
}
