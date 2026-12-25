//go:build integration

package admin

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"

	"github.com/J0es1ick/Scheduler/internal/database"
	"github.com/google/uuid"
	"github.com/jmoiron/sqlx"
)

func TestDeleteSupportRequest(t *testing.T) {
	ctx := context.Background()
	db, err := sqlx.Connect("pgx", os.Getenv("TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if err = database.ApplyMigrations(ctx, db); err != nil {
		t.Fatal(err)
	}
	user, actor := uuid.NewString(), uuid.NewString()
	defer db.Exec(`DELETE FROM users WHERE id IN ($1,$2)`, user, actor)
	defer db.Exec(`DELETE FROM admin_audit_logs WHERE actor_id=$1`, actor)
	db.MustExec(`INSERT INTO users(id,is_admin,admin_role) VALUES($1,FALSE,'none'),($2,TRUE,'support')`, user, actor)
	store := NewStore(db)
	auth := NewAuthManager("", "", false, false)
	auth.UseSessionStore(store)
	server := &Server{store: store, auth: auth}
	mux := http.NewServeMux()
	server.protected(mux, "DELETE /api/support-requests/{id}", server.handleDeleteSupportRequest)
	remove := func(id, status, role string, csrf bool, want int) {
		t.Helper()
		db.MustExec(`UPDATE users SET admin_role=$2 WHERE id=$1`, actor, role)
		login := httptest.NewRecorder()
		identity, err := auth.IssueSession(login, AdminIdentity{ID: actor, Name: "Support", Role: role, AuthMethod: "telegram"})
		if err != nil {
			t.Fatal(err)
		}
		req := httptest.NewRequest(http.MethodDelete, "/api/support-requests/"+id+"?status="+status, nil)
		req.AddCookie(login.Result().Cookies()[0])
		if csrf {
			req.Header.Set("X-CSRF-Token", identity.CSRFToken)
		}
		response := httptest.NewRecorder()
		mux.ServeHTTP(response, req)
		if response.Code != want {
			t.Fatalf("delete %s as %s: got %d, want %d: %s", status, role, response.Code, want, response.Body.String())
		}
	}
	for _, status := range []string{"pending", "approved", "rejected"} {
		id := uuid.NewString()
		db.MustExec(`INSERT INTO support_requests(id,user_id,request_type,details) VALUES($1,$2,'feedback','Synthetic support request')`, id, user)
		db.MustExec(`INSERT INTO bot_outbox(id,user_id,request_id,kind,body) VALUES($1,$2,$3,'support_request','Synthetic alert')`, id+":alert", actor, id)
		if status == "pending" {
			remove(id, status, "read_only", true, 403)
			remove(id, status, "support", false, 403)
			remove(id, "invalid", "support", true, 400)
		} else {
			if err = store.ResolveSupportRequest(ctx, id, status, "Synthetic answer", actor); err != nil {
				t.Fatal(err)
			}
			remove(id, "pending", "support", true, 409)
		}
		remove(id, status, "support", true, 200)
		remove(id, status, "support", true, 404)
		var ok bool
		err = db.Get(&ok, `SELECT NOT EXISTS(SELECT 1 FROM support_requests WHERE id=$1)
			AND NOT EXISTS(SELECT 1 FROM bot_outbox WHERE id=$1||':alert')
			AND EXISTS(SELECT 1 FROM bot_outbox WHERE id=$1||':resolution' AND status='pending' AND request_id IS NULL) = $2
			AND (SELECT count(*) FROM admin_audit_logs WHERE object_id=$1 AND action='delete_support_request' AND actor_id=$3) = 1`,
			id, status != "pending", actor)
		if err != nil || !ok {
			t.Fatalf("unexpected request, outbox or audit state after deleting %s: %v", status, err)
		}
	}
}
