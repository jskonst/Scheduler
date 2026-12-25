package admin

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/J0es1ick/Scheduler/internal/assistant"
)

func TestSchedulerAILiveSettings(t *testing.T) {
	db := schedulerDB(t)
	db.MustExec("INSERT INTO users(id) VALUES ('101'); UPDATE messenger_settings SET enabled=true WHERE channel='max'; UPDATE scheduler_accounts SET max_id=202 WHERE owner_id='101'")
	s := &Server{store: NewStore(db), ai: &assistant.Engine{DB: db}}
	call := func(role, payload string, want int) string {
		t.Helper()
		r := httptest.NewRequest("POST", "/api/ai/manage", strings.NewReader(payload))
		r.Header.Set("Content-Type", "application/json")
		r = r.WithContext(context.WithValue(r.Context(), identityContextKey{}, AdminIdentity{ID: "101", Role: role}))
		out := httptest.NewRecorder()
		if payload == "" {
			s.aiOverview(out, r)
		} else {
			s.aiManage(out, r)
		}
		if out.Code != want {
			t.Fatalf("%s: %d %s", payload, out.Code, out.Body.String())
		}
		return out.Body.String()
	}
	ask := func(surface, text string) string {
		t.Helper()
		id := "101"
		if surface == "max" {
			id = "202"
		}
		result, err := s.ai.Talk(t.Context(), assistant.Input{Surface: surface, User: id, Text: text, ID: surface + text})
		if err != nil {
			t.Fatal(surface, text, err)
		}
		return result.Text
	}
	toggle := func(version int, surface string, on bool) string {
		return fmt.Sprintf(`{"action":"toggle","version":%d,"surface":"%s","enabled":%t}`, version, surface, on)
	}
	if !strings.Contains(ask("telegram", "привет"), "Scheduler AI") {
		t.Fatal("missing intro")
	}
	call("admin", toggle(1, "all", false), 403)
	call("owner", toggle(1, "other", false), 400)
	call("owner", `{"action":"toggle","surface":"all","version":1}`, 400)
	call("owner", toggle(1, "mini", false), 200)
	if ask("mini", "привет") != assistant.DisabledMessage || ask("telegram", "привет") == "" || ask("max", "привет") == "" {
		t.Fatal("channel isolation")
	}
	call("owner", toggle(1, "all", false), 409)
	call("owner", `{"action":"settings","threshold":15,"auto_training":false,"interval_days":8,"version":2}`, 200)
	call("owner", `{"action":"settings","threshold":0,"interval_days":7,"version":3}`, 400)
	db.MustExec(`INSERT INTO ai_pending(account_id,surface,ticket,proposal,expires_at) SELECT id,'telegram',gen_random_uuid(),'{}',now()+interval '1 minute' FROM scheduler_accounts ON CONFLICT DO NOTHING`)
	call("admin", toggle(3, "auto_training", true), 403)
	call("owner", toggle(3, "auto_training", true), 200)
	call("owner", toggle(3, "auto_training", false), 409)
	call("owner", toggle(4, "auto_training", false), 200)
	var pending int
	if err := db.Get(&pending, "SELECT count(*) FROM ai_pending"); err != nil || pending != 1 || !s.ai.Enabled(t.Context(), "telegram") {
		t.Fatal("training switch affected assistant actions", pending, err)
	}
	call("owner", toggle(5, "all", false), 200)
	for _, surface := range []string{"telegram", "max", "mini"} {
		if ask(surface, "/ai") != assistant.DisabledMessage || s.ai.Enabled(t.Context(), surface) {
			t.Fatal(surface)
		}
	}
	if ask("telegram", "привет") != "" || !strings.Contains(ask("telegram", "конфиденциальность"), "обучении") {
		t.Fatal("fallback or consent")
	}
	var n int
	if err := db.Get(&n, "SELECT count(*) FROM ai_pending"); err != nil || n != 0 {
		t.Fatal(n, err)
	}
	call("owner", toggle(6, "all", true), 200)
	if ask("max", "привет") == "" || ask("mini", "привет") != assistant.DisabledMessage {
		t.Fatal("lost overrides")
	}
	var state struct {
		Settings []struct {
			Enabled   bool
			Threshold int
			Auto      bool `json:"auto_training"`
			Interval  int  `json:"interval_days"`
		}
	}
	if err := json.Unmarshal([]byte(call("owner", "", 200)), &state); err != nil || len(state.Settings) != 1 || !state.Settings[0].Enabled || state.Settings[0].Auto || state.Settings[0].Threshold != 15 || state.Settings[0].Interval != 8 {
		t.Fatalf("%+v %v", state, err)
	}
	if strings.Contains(call("admin", "", 200), `"settings"`) {
		t.Fatal("private settings disclosed")
	}
	if err := db.Get(&n, "SELECT count(*) FROM ai_events WHERE action='toggle'"); err != nil || n != 5 {
		t.Fatal(n, err)
	}
}
