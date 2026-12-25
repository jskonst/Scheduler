package admin

import (
	"context"
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/J0es1ick/Scheduler/internal/assistant"
)

func TestSchedulerAIDictionaryScopes(t *testing.T) {
	db := schedulerDB(t)
	db.MustExec("INSERT INTO users(id) VALUES ('101')")
	db.MustExec("INSERT INTO universities(id,name) VALUES ('u1','Университет 1'),('u2','Университет 2')")
	s := &Server{store: NewStore(db), ai: &assistant.Engine{DB: db}}
	call := func(role, action, university, name string, status int) string {
		t.Helper()
		input := manageAI{ID: "граф", Kind: "subject", Value: name, University: university, Action: action}
		data, _ := json.Marshal(input)
		req := httptest.NewRequest("POST", "/api/ai/manage", strings.NewReader(string(data)))
		req.Header.Set("Content-Type", "application/json")
		req = req.WithContext(context.WithValue(req.Context(), identityContextKey{}, AdminIdentity{ID: "101", Role: role}))
		out := httptest.NewRecorder()
		if action == "" {
			s.aiOverview(out, req)
		} else {
			s.aiManage(out, req)
		}
		if out.Code != status {
			t.Fatalf("%s %s: %d %s", role, action, out.Code, out.Body.String())
		}
		return out.Body.String()
	}
	call("admin", "alias", "u1", "Графика", 403)
	call("owner", "alias", "", "Графика", 200)
	call("owner", "alias", "u1", "Инженерная графика", 200)
	call("owner", "alias", "u2", "Графика", 200)
	call("owner", "alias", "u2", "Компьютерная графика", 200)
	call("owner", "remove_alias", "u3", "", 409)
	call("owner", "remove_alias", "u1", "", 200)
	raw := call("owner", "", "", "", 200)
	var data struct {
		Universities []struct{ ID string }
		Dictionary   []struct {
			University string `json:"university_id"`
			Value      string
		}
	}
	if err := json.Unmarshal([]byte(raw), &data); err != nil || len(data.Universities) < 2 || len(data.Dictionary) != 2 || data.Dictionary[0].University != "" || data.Dictionary[0].Value != "Графика" || data.Dictionary[1].University != "u2" || data.Dictionary[1].Value != "Компьютерная графика" {
		t.Fatal(err, raw)
	}
}
