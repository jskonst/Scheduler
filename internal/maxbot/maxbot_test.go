package maxbot

import (
	"context"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/database"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/messenger"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/google/uuid"
	_ "github.com/jackc/pgx/v5/stdlib"
	"github.com/jmoiron/sqlx"
)

func TestMaxAPI(t *testing.T) {
	for _, base := range []string{"http://bot.test", "https://u@bot.test", "https://bot.test:9443", "https://bot.test?token=x"} {
		if New(nil, "example", "secret", base) != nil {
			t.Fatal(base)
		}
	}
	b := New(nil, "example", "secret", "https://bot.test/")
	if b.URL() != "https://bot.test/api/max/webhook" {
		t.Fatal(b.URL())
	}
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "example" || r.RequestURI != "/subscriptions" || r.Method != "POST" {
			t.Error("wrong request")
		}
		var body struct {
			URL, Secret string
			Types       []string `json:"update_types"`
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || body.URL != b.URL() || body.Secret != "secret" || len(body.Types) != 2 {
			t.Error(body)
		}
		fmt.Fprint(w, `{"success":true}`)
	}))
	defer server.Close()
	if err := b.AddTrustedCA("not a certificate"); err == nil {
		t.Fatal("accepted invalid PEM")
	}
	cert := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw})
	if err := b.AddTrustedCA(string(cert)); err != nil {
		t.Fatal(err)
	}
	b.endpoint = server.URL
	if err := b.Register(t.Context()); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		secret, payload string
		want            int
	}{
		{"wrong", "{}", 403}, {"secret", "[", 400}, {"secret", `{"update_type":"message_created","message":{"sender":{"user_id":42},"recipient":{"chat_type":"chat"},"body":{"mid":"m","text":"abc"}}}`, 200},
		{"secret", `{"update_type":"message_created","message":{"sender":{"user_id":42,"is_bot":true},"recipient":{"chat_type":"dialog"},"body":{"mid":"m","text":"abc"}}}`, 200},
	} {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest("POST", WebhookPath, strings.NewReader(test.payload))
		req.Header.Set("X-Max-Bot-Api-Secret", test.secret)
		b.ServeHTTP(rec, req)
		if rec.Code != test.want {
			t.Fatal(rec.Code)
		}
	}
}

func TestMaxDialogAndChannelIsolation(t *testing.T) {
	dsn := os.Getenv("TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("requires TEST_DATABASE_URL")
	}
	ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancel()
	root, err := sqlx.ConnectContext(ctx, "pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer root.Close()
	schema := "max_test_" + strings.ReplaceAll(uuid.NewString(), "-", "")
	root.MustExec("CREATE SCHEMA " + schema)
	defer root.MustExec("DROP SCHEMA " + schema + " CASCADE")
	u, err := url.Parse(dsn)
	if err != nil {
		t.Fatal(err)
	}
	query := u.Query()
	query.Set("search_path", schema)
	u.RawQuery = query.Encode()
	db, err := sqlx.ConnectContext(ctx, "pgx", u.String())
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	if err := database.ApplyMigrations(ctx, db); err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{"alpha", "beta"} {
		if _, err := repository.NewUniversityRepository(db).CreateUniversity(ctx, id, id, id, "", true); err != nil {
			t.Fatal(err)
		}
		if _, err := repository.NewGroupRepository(db).CreateGroup(ctx, id+"-1", id, "ABC-1", true); err != nil {
			t.Fatal(err)
		}
	}
	b := New(db, "testvalue", "secret", "https://bot.test")
	tg := messenger.Scope{DB: db, Channel: messenger.Telegram}
	item, err := tg.Read(ctx)
	if err != nil || !item.Includes("alpha") {
		t.Fatal(item, err)
	}
	item.All = false
	item.IDs = []string{"alpha"}
	if _, err = messenger.Save(ctx, db, item); err != nil {
		t.Fatal(err)
	}
	if _, err = messenger.Save(ctx, db, item); err != messenger.ErrConflict {
		t.Fatal(err)
	}
	item, err = b.scope.Read(ctx)
	if err != nil || item.Enabled {
		t.Fatal(item, err)
	}
	item.Enabled = true
	item.All = false
	item.IDs = []string{"missing"}
	if _, err = messenger.Save(ctx, db, item); err != messenger.ErrInvalid {
		t.Fatal(err)
	}
	item.IDs = []string{"beta"}
	item, err = messenger.Save(ctx, db, item)
	if err != nil {
		t.Fatal(err)
	}
	if allowed, err := tg.Allows(ctx, "beta"); err != nil || allowed {
		t.Fatal(allowed, err)
	}
	db.MustExec("INSERT INTO users(id) VALUES('42')")
	if err := repository.NewUserRepository(db).SetTeacher(ctx, "42", "beta", "Семёнов И. В."); err == nil {
		t.Fatal("disabled Telegram university accepted")
	}
	if err := repository.NewSubscriptionRepository(db).SubscribeAndSetDefault(ctx, "disabled", "42", "beta-1"); err == nil {
		t.Fatal("disabled group accepted")
	}
	from := time.Now().AddDate(0, 0, -10)
	to := time.Now().AddDate(0, 0, 10)
	if _, err := repository.NewSemesterRepository(db).CreateSemester(ctx, "term", "beta", "Term", from, to); err != nil {
		t.Fatal(err)
	}
	for day := 1; day <= 7; day++ {
		if err := repository.NewLessonRepository(db).UpsertLesson(ctx, domain.Lesson{
			ID: fmt.Sprintf("lesson-%d", day), UniversityID: "beta", SemesterID: "term", GroupID: "beta-1", DayOfWeek: day,
			TimeStart: "08:00", TimeEnd: "09:35", WeekType: domain.WeekTypeEvery, Subject: "Лекция", Teacher: "Семёнов И. В.",
			Type: domain.LessonTypeLecture, Room: "111", ValidFrom: &from, ValidTo: &to, UpdatedAt: time.Now(),
		}); err != nil {
			t.Fatal(err)
		}
	}
	replies := make(chan string, 10)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/uploads" {
			w.WriteHeader(415)
			return
		}
		if r.RequestURI != "/messages?user_id=42" || r.Header.Get("Authorization") != "testvalue" {
			t.Error("wrong request")
		}
		var body struct{ Text string }
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Error(err)
		}
		replies <- body.Text
		fmt.Fprint(w, "{}")
	}))
	defer server.Close()
	b.endpoint = server.URL
	for i, test := range []struct{ input, expected string }{
		{"/start", "beta"}, {"1", "роль"}, {"1", "группы"}, {"ABC-1", "ABC-1"}, {"1", "Лекция"}, {"/tomorrow", "Семёнов"},
		{"/change", "beta"}, {"1", "роль"}, {"2", "фамилию"}, {"семенов", "Семёнов"}, {"1", "ABC-1"}, {"/reset", "Аккаунт Scheduler"},
	} {
		payload := fmt.Sprintf(`{"update_type":"message_created","message":{"sender":{"user_id":42},"recipient":{"chat_type":"dialog"},"body":{"mid":"m%d","text":"%s"}}}`, i, test.input)
		if i == 0 {
			payload = `{"update_type":"bot_started","timestamp":123,"user":{"user_id":42}}`
		}
		for repeat := 0; repeat < 2; repeat++ {
			rec := httptest.NewRecorder()
			req := httptest.NewRequest("POST", WebhookPath, strings.NewReader(payload))
			req.Header.Set("X-Max-Bot-Api-Secret", "secret")
			b.ServeHTTP(rec, req)
			if rec.Code != 200 {
				t.Fatal(rec.Code)
			}
		}
		if err := b.process(ctx); err != nil {
			t.Fatal(err)
		}
		if err := b.process(ctx); err != nil {
			t.Fatal(err)
		}
		if len(replies) != 1 {
			t.Fatal("unexpected deliveries", i, len(replies))
		}
		reply := <-replies
		if !strings.Contains(reply, test.expected) || strings.Contains(reply, "alpha") {
			t.Fatal(i, reply)
		}
	}
	var count int
	if err = db.Get(&count, "SELECT COUNT(*) FROM max_profiles"); err != nil || count != 1 {
		t.Fatal(count, err)
	}
	if err = db.Get(&count, "SELECT COUNT(*) FROM users WHERE id='42' AND teacher_id IS NULL AND default_group_id IS NULL"); err != nil || count != 1 {
		t.Fatal(count, err)
	}
	msg, err := b.interact(ctx, "export", 42, &profile{Stage: "ready"}, "Расписание на неделю CSV")
	if err != nil || !strings.Contains(msg, "#account=") {
		t.Fatalf("file fallback %q %v", msg, err)
	}
	loc, err := time.LoadLocation("Europe/Moscow")
	if err != nil {
		t.Fatal(err)
	}
	tomorrow := time.Now().In(loc).AddDate(0, 0, 1)
	now := time.Date(tomorrow.Year(), tomorrow.Month(), tomorrow.Day(), 7, 56, 0, 0, loc)
	db.MustExec("UPDATE max_delivery_settings SET daily_time='07:00',reminder_minutes=5 WHERE max_id=42")
	for range 2 {
		if err = b.tick(ctx, now); err != nil {
			t.Fatal(err)
		}
	}
	if len(replies) != 2 {
		t.Fatalf("daily + reminder, got %d", len(replies))
	}
	for range 2 {
		if text := <-replies; !strings.Contains(text, "Лекция") || !strings.Contains(text, "ABC-1") {
			t.Fatal(text)
		}
	}
	item.Enabled = false
	if _, err = messenger.Save(ctx, db, item); err != nil {
		t.Fatal(err)
	}
	if err = b.tick(ctx, now.AddDate(0, 0, 1)); err != nil || len(replies) != 0 {
		t.Fatal("disabled deliveries", err)
	}
	rec := httptest.NewRecorder()
	req := httptest.NewRequest("POST", WebhookPath, strings.NewReader(`{"update_type":"bot_started","timestamp":124,"user":{"user_id":42}}`))
	req.Header.Set("X-Max-Bot-Api-Secret", "secret")
	b.ServeHTTP(rec, req)
	if err = db.Get(&count, "SELECT COUNT(*) FROM max_inbox WHERE finished_at IS NULL"); err != nil || count != 0 {
		t.Fatal(count, err)
	}
}
