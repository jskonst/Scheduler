package admin

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/database"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
	"github.com/google/uuid"
	_ "github.com/jackc/pgx/v5/stdlib"
	"github.com/jmoiron/sqlx"
)

func schedulerDB(t *testing.T) *sqlx.DB {
	t.Helper()
	dsn := os.Getenv("TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("requires TEST_DATABASE_URL")
	}
	root, err := sqlx.Connect("pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	schema := "ai_" + strings.ReplaceAll(uuid.NewString(), "-", "")
	root.MustExec("CREATE SCHEMA " + schema)
	t.Cleanup(func() { root.MustExec("DROP SCHEMA " + schema + " CASCADE"); root.Close() })
	u, err := url.Parse(dsn)
	if err != nil {
		t.Fatal(err)
	}
	q := u.Query()
	q.Set("search_path", schema)
	u.RawQuery = q.Encode()
	db, err := sqlx.Connect("pgx", u.String())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	if err = database.ApplyMigrations(t.Context(), db); err != nil {
		t.Fatal(err)
	}
	return db
}

func TestSchedulerAIJourney(t *testing.T) {
	db := schedulerDB(t)
	ctx := t.Context()
	now := time.Date(2026, 12, 21, 10, 5, 0, 0, time.FixedZone("MSK", 10800))
	engine := &assistant.Engine{DB: db, Now: func() time.Time { return now }, PublicURL: "https://test.invalid"}
	if _, err := repository.NewUniversityRepository(db).CreateUniversity(ctx, "chem", "ИГХТУ", "Хим", "", true); err != nil {
		t.Fatal(err)
	}
	for _, g := range []string{"4/147", "4/148"} {
		if _, err := repository.NewGroupRepository(db).CreateGroup(ctx, g, "chem", g, true); err != nil {
			t.Fatal(err)
		}
	}
	from, to := now.AddDate(0, 0, -10), now.AddDate(0, 0, 20)
	if _, err := repository.NewSemesterRepository(db).CreateSemester(ctx, "term", "chem", "Term", from, to); err != nil {
		t.Fatal(err)
	}
	for i := 1; i <= 7; i++ {
		if err := repository.NewLessonRepository(db).UpsertLesson(ctx, domain.Lesson{ID: fmt.Sprint("L", i), UniversityID: "chem", SemesterID: "term", GroupID: "4/147", DayOfWeek: i, TimeStart: "08:00", TimeEnd: "09:30", WeekType: domain.WeekTypeEvery, Subject: "Математика", Teacher: "Иванова Е. А.", Type: domain.LessonTypeLecture, Room: "111", ValidFrom: &from, ValidTo: &to, UpdatedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	db.MustExec("INSERT INTO users(id) VALUES ('42'),('43');UPDATE messenger_settings SET enabled=true WHERE channel='max'")
	if _, err := engine.EnsureMax(ctx, 42); err != nil {
		t.Fatal(err)
	}
	if output := os.Getenv("SCHEDULER_AI_VERIFY"); output != "" {
		cmd := exec.CommandContext(ctx, "python", "-m", "ai.server", "--model", os.Getenv("SCHEDULER_AI_TEST_MODEL"), "--port", "0")
		cmd.Dir = "../.."
		pipe, err := cmd.StdoutPipe()
		if err != nil {
			t.Fatal(err)
		}
		if err = cmd.Start(); err != nil {
			t.Fatal(err)
		}
		defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait() }()
		line, err := bufio.NewReader(pipe).ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		var port uint16
		if _, err = fmt.Sscanf(line, "http://127.0.0.1:%d", &port); err != nil {
			t.Fatal(err)
		}
		engine.Parser = assistant.NewClient(port)
	}
	ask := func(surface, text, want string) assistant.Result {
		t.Helper()
		r, err := engine.Talk(ctx, assistant.Input{Surface: surface, User: "42", Text: text, ID: uuid.NewString()})
		if err != nil || !strings.Contains(r.Text, want) {
			t.Fatalf("%s %q => %+v %v", surface, text, r, err)
		}
		return r
	}
	ask("telegram", "Я студент ИГХТУ группа 4/147", "Подтвердить")
	ask("max", "да", "Нет действующего")
	ask("telegram", "да", "Готово")
	ask("telegram", "4 148", "4/148")
	ask("telegram", "Я студент ИГХТУ группа 4/174", "Уточните группу")
	ask("telegram", "1", "Подтвердить")
	ask("telegram", "нет", "Отменено")
	ask("telegram", "Поставь напоминание за 15 минут", "15 мин")
	card, err := engine.Talk(ctx, assistant.Input{User: "42", Surface: "mini", Text: "Поставь здесь 305-ю", Target: "4/147", Date: "2026-12-21", Lesson: "L1", ID: uuid.NewString()})
	if err != nil || !strings.Contains(card.Text, "111 → 305") || card.Ticket == "" {
		t.Fatal("lesson", card, err)
	}
	ask("mini", "отмена", "Отменено")
	if engine.Parser != nil {
		ask("telegram", "Я преподаватель ИГХТУ Иванова Е. А.", "Подтвердить")
		ask("telegram", "да", "Готово")
		ask("telegram", "Подписаться 4/148", "только для просмотра")
		ask("telegram", "Я студент ИГХТУ 4/147", "Подтвердить")
		ask("telegram", "да", "Готово")
	}
	ask("telegram", "Переведи меня на 4/148 и присылай расписание в семь утра", "07:00")
	ask("telegram", "отмена", "Отменено")
	ask("telegram", "Присылай расписание каждый день в 07:00", "07:00")
	ask("telegram", "Переведи меня на 4/148 и присылай расписание в 08:00", "Подтвердить")
	ask("mini", "да", "Нет действующего")
	ask("telegram", "отмена", "Отменено")
	ask("telegram", "Не меняй группу на 4/148", "Ничего")
	ask("mini", "Где первая пара завтра?", "111")
	now = now.Add(29 * time.Minute)
	ask("telegram", "А кто её ведёт?", "Иванова")
	ask("mini", "Где она будет?", "111")
	if engine.Parser != nil {
		ask("mini", "Сколько пар в среду у 4/147?", "Всего пар — 1")
		ask("telegram", "а в пятницу?", "25.12.2026")
		ask("mini", "первая пара", "Первая пара")
		ask("telegram", "кто её ведёт?", "Иванова")
		ask("mini", "во вторник", "22.12.2026")
		ask("telegram", "вернись к вопросу про количество пар", "25.12.2026")
		ask("telegram", "/new", "сброшен")
		ask("mini", "Сколько пар по математике завтра?", "Всего пар — 1")
		ask("telegram", "А в среду?", "Математика")
		ask("telegram", "Сколько пар по астрономии завтра?", "Не нашёл такую дисциплину")
		ask("telegram", "А в пятницу?", "уточните дисциплину")
		ask("telegram", "отмена", "Отменено")
		ask("telegram", "А в пятницу?", "Математика")
		testSubjectChoices(t, db, ask, now, from, to)
	}
	now = now.Add(30 * time.Minute)
	ask("mini", "Поставь здесь 305-ю, запиши к нему задачи 5 и 6", "Уточните занятие")
	ask("mini", "отмена", "Отменено")
	p := ask("telegram", "Завтра математика в 305-й, запиши к нему задачи 5 и 6", "Подтвердить")
	in := assistant.Input{ID: "replay", Surface: "telegram", Ticket: p.Ticket, Text: "да", User: "42"}
	for range 2 {
		r, err := engine.Talk(ctx, in)
		if err != nil || !strings.Contains(r.Text, "Готово") {
			t.Fatal(r, err)
		}
	}
	ask("telegram", "да", "Нет действующего")
	ask("mini", "Завтра", "305")
	var n int
	if err := db.Get(&n, "SELECT count(*) FROM personal_notes WHERE user_id='42'"); err != nil || n != 1 {
		t.Fatal(err, n)
	}
	r := ask("telegram", "Сохрани мои пары на месяц для импорта в календарь", "ICS")
	if len(r.Files) != 1 || !strings.Contains(string(r.Files[0].Data), "305") || strings.Contains(string(r.Files[0].Data), "задачи") {
		t.Fatal("export")
	}
	ask("telegram", "Сообщи об ошибке завтра на первой паре неверная аудитория", "поддержку")
	ask("telegram", "да", "отправлено")
	ask("telegram", "да", "Нет действующего")
	if err := db.Get(&n, "SELECT count(*) FROM support_requests"); err != nil || n != 1 {
		t.Fatal(err, n)
	}
	server := &Server{store: NewStore(db), ai: engine}
	session := func(channel, id string) string {
		link, err := engine.AccessURL(ctx, channel, id)
		if err != nil {
			t.Fatal(err)
		}
		_, token, _ := strings.Cut(link, "#account=")
		return token
	}
	run := func(token, action, code string) accessResult {
		t.Helper()
		out, err := server.access(ctx, accessRequest{Token: token, Action: action, Code: code})
		if err != nil {
			t.Fatal(action, err)
		}
		return out
	}
	db.MustExec("UPDATE max_delivery_settings SET reminder_minutes=15 WHERE max_id=42")
	a, b := session("telegram", "42"), session("max", "42")
	offer := run(a, "offer", "")
	run(b, "join", offer.Code)
	run(a, "review", "")
	run(a, "merge", "")
	if err := db.Get(&n, "SELECT count(*) FROM max_delivery_settings WHERE max_id=42 AND reminder_minutes=15"); err != nil || n != 1 {
		t.Fatal("lost MAX reminder", err)
	}
	link, err := engine.DownloadURL(ctx, "42", "chem", r.Files)
	if err != nil {
		t.Fatal(err)
	}
	_, secret, _ := strings.Cut(link, "#account=")
	getFile := func() bool {
		rec := httptest.NewRecorder()
		if !server.download(rec, httptest.NewRequest("POST", "/api/account/access", nil), accessRequest{Token: secret, Action: "download:0:" + r.Files[0].Name}) {
			return false
		}
		return rec.Body.String() == string(r.Files[0].Data)
	}
	if !getFile() {
		t.Fatal("temporary download")
	}
	if _, err := server.access(ctx, accessRequest{Token: secret, Action: "backup"}); err == nil {
		t.Fatal("download URL granted account access")
	}
	ask("max", "завтра", "305")
	ask("max", "Присылай расписание в 09:00", "09:00")
	if err := db.Get(&n, "SELECT count(*) FROM users WHERE id='42' AND daily_time='07:00' AND default_group_id='4/147'"); err != nil || n != 1 {
		t.Fatal("mixed channels", err)
	}
	db.MustExec("UPDATE messenger_settings SET all_universities=false WHERE channel='max'")
	ask("max", "завтра", "временно недоступно")
	if getFile() {
		t.Fatal("catalog restriction bypassed by download")
	}
	ask("telegram", "завтра", "305")
	db.MustExec("UPDATE messenger_settings SET all_universities=true WHERE channel='max'")
	db.MustExec("UPDATE scheduler_access SET expires_at=now() WHERE purpose='download'")
	if getFile() {
		t.Fatal("expired download")
	}
	code := run(session("telegram", "42"), "backup", "").Code
	if err := db.Get(&n, "SELECT count(*) FROM bot_outbox WHERE user_id='42' AND kind='account_access' AND position($1 in body)=0", code); err != nil || n < 2 {
		t.Fatal("missing account alert", err, n)
	}
	if err := db.Get(&n, "SELECT count(*) FROM max_inbox WHERE user_id=42 AND response IS NOT NULL AND position($1 in response)=0", code); err != nil || n < 2 {
		t.Fatal("missing MAX account alert", err, n)
	}
	newToken := session("telegram", "43")
	run(newToken, "recover", code)
	run(newToken, "restore", "")
	if _, err := server.access(ctx, accessRequest{Token: session("telegram", "42"), Action: "recover", Code: code}); err == nil {
		t.Fatal("code reused")
	}
	if err := db.Get(&n, "SELECT count(*) FROM personal_notes WHERE user_id='43'"); err != nil || n != 1 {
		t.Fatal("lost notes", err, n)
	}
	if output := os.Getenv("SCHEDULER_AI_VERIFY"); output != "" {
		read, err := os.ReadFile(filepath.Join(filepath.Dir(output), "read.json"))
		if err != nil {
			t.Fatal(err)
		}
		var phrases []struct{ Text, Context string }
		if err = json.Unmarshal(read, &phrases); err != nil {
			t.Fatal(err)
		}
		critical := 0
		for _, row := range phrases {
			text := row.Text
			input := assistant.Input{User: "43", Surface: "telegram", Text: text, ID: uuid.NewString()}
			switch row.Context {
			case "lesson":
				input.Target = "4/147"
				input.Date = "2026-12-21"
				input.Lesson = "L1"
				input.Surface = "mini"
			case "setup":
				input.User = "42"
			case "free":
			default:
				t.Fatal("unexpected context", row.Context)
			}
			r, err := engine.Talk(ctx, input)
			if err != nil {
				t.Fatal(err)
			}
			if len(r.Changed) > 0 || r.Ticket != "" {
				critical++
				t.Logf("unexpected action for %q", text)
			}
		}
		good := 0
		queries := map[string]string{"4/174": "4/147", "4/184": "4/148", "4/14": "4/147", "4/149": "4/148"}
		for _, name := range []string{"ИВТ-21", "ИВТ-22", "ЭН-32", "ХТ-17", "МК-37", "ИСТ-31", "ЭФ-13", "ФХ-12", "ЮР-28", "1-ЭЭ-В", "2-ИВТ-А", "БИО-224", "ИС-410", "МТ-17", "РФ-32", "РФ-35", "РФ-36", "РФ-37", "РФ-38", "РФ-39"} {
			if _, err := repository.NewGroupRepository(db).CreateGroup(ctx, name, "chem", name, true); err != nil {
				t.Fatal(err)
			}
		}
		for query, name := range map[string]string{"ИВТ-12": "ИВТ-21", "ИВ-22": "ИВТ-22", "ЭН-23": "ЭН-32", "ХТТ-17": "ХТ-17", "М-К37": "МК-37", "ИТС-31": "ИСТ-31", "ЭФ-31": "ЭФ-13", "ФХ1-12": "ФХ-12", "ЮР-2": "ЮР-28", "1-ЭЭ-Г": "1-ЭЭ-В", "2-ИТВ-А": "2-ИВТ-А", "БИО-242": "БИО-224", "ИС-411": "ИС-410", "МТ-71": "МТ-17", "РФ-93": "РФ-39", "РФ-63": "РФ-36", "РФ-73": "РФ-37", "РФ-83": "РФ-38"} {
			queries[query] = name
		}
		for query, want := range queries {
			group, items, err := catalog.LookupGroup(ctx, repository.NewGroupRepository(db), "chem", query)
			if err != nil {
				t.Fatal(err)
			}
			if group != nil && group.Name == want {
				good++
				continue
			}
			for _, candidate := range items[:min(len(items), 3)] {
				if candidate.Name == want {
					good++
					break
				}
			}
		}
		data, _ := json.Marshal(map[string]any{"group_count": len(queries), "top3": float64(good) / float64(len(queries)), "critical": critical, "critical_count": len(phrases) + 1, "read_checked": len(phrases)})
		if err := os.WriteFile(output, data, 0600); err != nil {
			t.Fatal(err)
		}
	}
}

type uncertainParser struct{}

func (uncertainParser) Parse(_ context.Context, r assistant.Request) (assistant.Analysis, error) {
	return assistant.Analysis{Schema: 1, Version: strings.Repeat("a", 64), Confidence: .12, Actions: []assistant.Action{{Intent: "unknown", End: len([]rune(r.Text))}}}, nil
}

func TestSchedulerAIConsentAndRelease(t *testing.T) {
	db := schedulerDB(t)
	db.MustExec("INSERT INTO users(id) VALUES ('123')")
	engine := &assistant.Engine{DB: db, Parser: uncertainParser{}}
	send := func(text, ticket string) assistant.Result {
		t.Helper()
		result, err := engine.Talk(t.Context(), assistant.Input{ID: uuid.NewString(), User: "123", Surface: "telegram", Text: text, Ticket: ticket})
		if err != nil {
			t.Fatal(err)
		}
		return result
	}
	check := func(query string, want int) {
		t.Helper()
		var n int
		if err := db.Get(&n, query); err != nil || n != want {
			t.Fatalf("%s got %d want %d %v", query, n, want, err)
		}
	}
	count := "SELECT count(*) FROM ai_examples"
	send("что завтра", "")
	check(count, 0)
	old := send("Помогать улучшать Scheduler AI", "")
	current := send("Помогать улучшать Scheduler AI", "")
	send("да", old.Ticket)
	check("SELECT count(*) FROM scheduler_accounts WHERE training_consent", 0)
	send("да", current.Ticket)
	check("SELECT count(*) FROM scheduler_accounts WHERE training_consent", 1)
	send("какие пары завтра у Петрова", "")
	send("какие пары завтра у 4/147", "")
	send("что завтра "+assistant.AccessSecret(), "")
	check(count, 0)
	send("что завтра", "")
	send("что завтра", "")
	check(count, 1)
	db.MustExec("INSERT INTO ai_runs(reason,status,version) VALUES('manual','verified',repeat('a',64));INSERT INTO ai_run_examples SELECT ai_runs.id, ai_examples.id FROM ai_runs CROSS JOIN ai_examples")
	server := &Server{store: NewStore(db), ai: engine}
	var run string
	if err := db.Get(&run, "SELECT id::text FROM ai_runs"); err != nil {
		t.Fatal(err)
	}
	publish := func(role string, want int) {
		t.Helper()
		body, _ := json.Marshal(manageAI{Action: "publish", ID: run})
		req := httptest.NewRequest("POST", "/api/ai/manage", strings.NewReader(string(body)))
		req.Header.Set("Content-Type", "application/json")
		req = req.WithContext(context.WithValue(req.Context(), identityContextKey{}, AdminIdentity{ID: "123", Role: role}))
		rec := httptest.NewRecorder()
		server.aiManage(rec, req)
		if rec.Code != want {
			t.Fatalf("publish %s %d %s", role, rec.Code, rec.Body.String())
		}
	}
	publish("admin", 403)
	publish("owner", 409)
	db.MustExec(`UPDATE ai_runs SET metrics='{"simple":0.95,"combined":0.9,"top3":0.97,"critical":0,"simple_count":100,"combined_count":10,"critical_count":10,"group_count":100,"read_only":9,"read_checked":9}'`)
	publish("owner", 200)
	send("Отключить обучение!", "")
	check(count, 0)
	check("SELECT count(*) FROM ai_contributions", 0)
	check("SELECT count(*) FROM ai_runs WHERE invalidated AND active", 1)
	publish("owner", 409)
	send("когда пары завтра", "")
	check(count, 0)
}
