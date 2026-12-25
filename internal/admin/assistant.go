package admin

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/jmoiron/sqlx"
)

func (s *Server) registerAIRoutes(mux *http.ServeMux) {
	s.personalRoute(mux, "POST /api/personal/chat", s.handleChat)
	mux.HandleFunc("POST /api/account/access", s.handleAccount)
	s.protected(mux, "GET /api/ai/overview", s.aiOverview)
	s.protected(mux, "POST /api/ai/manage", s.aiManage)
}

func (s *Server) handleChat(w http.ResponseWriter, r *http.Request) {
	var in assistant.Input
	if decodeJSON(w, r, &in) != nil {
		writeAPIError(w, 400, "Проверьте запрос")
		return
	}
	in.User = identityFromContext(r.Context()).ID
	in.Surface = "mini"
	out, err := s.ai.Talk(r.Context(), in)
	if errors.Is(err, assistant.ErrInvalid) {
		writeAPIError(w, 400, "Проверьте текст сообщения")
		return
	}
	if err != nil {
		s.personalError(w, err)
		return
	}
	if out.Text == "" {
		out.Text = assistant.DisabledMessage
	}
	writeJSON(w, 200, out)
}

type aiRights struct {
	Stats      bool `json:"stats"`
	Examples   bool `json:"examples"`
	Dictionary bool `json:"dictionary"`
}

func permissions(ctx context.Context, db sqlx.QueryerContext, user AdminIdentity) (aiRights, error) {
	if user.Role == "owner" {
		return aiRights{true, true, true}, nil
	}
	var rights aiRights
	err := sqlx.GetContext(ctx, db, &rights, `SELECT p.stats,p.examples,p.dictionary FROM ai_permissions p JOIN users u ON u.id=p.user_id AND u.is_admin WHERE p.user_id=$1`, user.ID)
	if errors.Is(err, sql.ErrNoRows) {
		return rights, nil
	}
	return rights, err
}

func (s *Server) aiOverview(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	user := identityFromContext(ctx)
	db := s.store.db
	rights, err := permissions(ctx, db, user)
	if err != nil {
		s.personalError(w, err)
		return
	}
	data := map[string]any{"rights": rights, "configured": s.ai.Parser != nil}
	sections := map[string]string{}
	if rights.Stats {
		sections["runs"] = "SELECT id,version,status,created_at,finished_at,reason,metrics,active,invalidated,published_at FROM ai_runs ORDER BY active DESC,created_at DESC LIMIT 25"
		sections["settings"] = `SELECT enabled, telegram_enabled, max_enabled, mini_enabled, auto_training, threshold, interval_days, version,
			(SELECT enabled FROM messenger_settings WHERE channel='telegram') AS telegram_available,
			(SELECT enabled FROM messenger_settings WHERE channel='max') AS max_available FROM ai_settings`
		if client, ok := s.ai.Parser.(*assistant.Client); ok {
			version, err := client.Health(ctx)
			if err == nil {
				data["loaded_version"] = version
			}
		}
	}
	if rights.Examples {
		sections["examples"] = "SELECT id,phrase,reason,labels FROM ai_examples ORDER BY labels IS NOT NULL,created_at LIMIT 100"
	}
	if rights.Dictionary {
		sections["dictionary"] = `SELECT alias,value,kind,'' AS university_id FROM ai_dictionary
			UNION ALL SELECT alias,value,'subject',university_id FROM ai_subject_aliases ORDER BY alias,university_id`
		sections["universities"] = "SELECT id,name FROM universities ORDER BY name,id"
	}
	if user.Role == "owner" {
		sections["admins"] = `SELECT id,coalesce(username,id) AS name,coalesce(stats,false) AS stats,coalesce(examples,false) AS examples,coalesce(dictionary,false) AS dictionary FROM users LEFT JOIN ai_permissions ON user_id=id WHERE is_admin AND admin_role<>'owner' ORDER BY id`
	}
	for k, query := range sections {
		var raw []byte
		if err = db.GetContext(ctx, &raw, "SELECT coalesce(json_agg(t),'[]') FROM ("+query+") AS t"); err != nil {
			s.personalError(w, err)
			return
		}
		data[k] = json.RawMessage(raw)
	}
	writeJSON(w, 200, data)
}

type manageAI struct {
	University   string   `json:"university_id"`
	Action       string   `json:"action"`
	ID           string   `json:"id"`
	Value        string   `json:"value"`
	Kind         string   `json:"kind"`
	Enabled      *bool    `json:"enabled"`
	AutoTraining *bool    `json:"auto_training"`
	Version      int64    `json:"version"`
	Surface      string   `json:"surface"`
	Threshold    int      `json:"threshold"`
	Interval     int      `json:"interval_days"`
	Rights       aiRights `json:"rights"`
}

func (s *Server) aiManage(w http.ResponseWriter, r *http.Request) {
	user := identityFromContext(r.Context())
	var in manageAI
	if decodeJSON(w, r, &in) != nil || len(in.ID) > 200 || len(in.Value) > 2048 {
		writeAPIError(w, 400, "Проверьте параметры")
		return
	}
	ctx := r.Context()
	tx, err := s.store.db.BeginTxx(ctx, nil)
	if err != nil {
		s.personalError(w, err)
		return
	}
	defer tx.Rollback()
	rights, err := permissions(ctx, tx, user)
	if err != nil {
		s.personalError(w, err)
		return
	}
	owner := user.Role == "owner"
	var result sql.Result
	switch {
	case owner && (in.Action == "settings" || in.Action == "toggle"):
		if !in.validSettings() {
			writeAPIError(w, 400, "Проверьте параметры Scheduler AI")
			return
		}
		result, err = in.updateSettings(ctx, tx)
		if in.Action == "toggle" {
			in.ID = in.Surface + ":off"
			if *in.Enabled {
				in.ID = in.Surface + ":on"
			}
		}
	case owner && in.Action == "permissions":
		result, err = tx.ExecContext(ctx, `INSERT INTO ai_permissions(user_id,examples,dictionary,stats) SELECT id,$2,$3,$4 FROM users WHERE id=$1 AND is_admin AND admin_role<>'owner' ON CONFLICT(user_id) DO UPDATE SET examples=$2,dictionary=$3,stats=$4`, in.ID, in.Rights.Examples, in.Rights.Dictionary, in.Rights.Stats)
	case owner && in.Action == "train":
		result, err = tx.ExecContext(ctx, "INSERT INTO ai_runs(reason) VALUES('manual') ON CONFLICT DO NOTHING")
	case owner && (in.Action == "publish" || in.Action == "rollback"):
		if _, err = tx.ExecContext(ctx, "UPDATE ai_runs SET active=false WHERE active"); err == nil {
			result, err = tx.ExecContext(ctx, `UPDATE ai_runs SET active=true,published_at=NOW() WHERE id=$1 AND NOT invalidated AND status='verified'
 AND (published_at IS NOT NULL OR $2='publish')
 AND (metrics->>'simple')::numeric BETWEEN 0.95 AND 1
 AND (metrics->>'combined')::numeric BETWEEN 0.90 AND 1
 AND (metrics->>'top3')::numeric BETWEEN 0.95 AND 1
 AND (metrics->>'critical')::int=0
 AND (metrics->>'read_only')::int>0 AND (metrics->>'read_checked')::int=(metrics->>'read_only')::int
 AND (metrics->>'simple_count')::int>0 AND (metrics->>'combined_count')::int>0
 AND (metrics->>'critical_count')::int>0 AND (metrics->>'group_count')::int>0
 AND version ~ '^[0-9a-f]{64}$'`, in.ID, in.Action)
		}
	case owner && in.Action == "compare":
		client, ok := s.ai.Parser.(*assistant.Client)
		if !ok {
			writeAPIError(w, 503, "Сервис модели недоступен")
			return
		}
		var version string
		if err = tx.GetContext(ctx, &version, "SELECT version FROM ai_runs WHERE id=$1 AND NOT invalidated AND status IN ('verified','failed')", in.ID); err != nil {
			writeAPIError(w, 409, "Версия недоступна")
			return
		}
		out, err := client.Compare(ctx, in.Value, version)
		if err != nil {
			writeAPIError(w, 503, "Версия модели не загружена")
			return
		}
		writeJSON(w, 200, out)
		return
	case rights.Examples && in.Action == "reject":
		result, err = tx.ExecContext(ctx, "DELETE FROM ai_examples WHERE id=$1", in.ID)
	case rights.Examples && in.Action == "approve" && validLabel(in.Value):
		result, err = tx.ExecContext(ctx, "UPDATE ai_examples SET labels=jsonb_build_object('label',$2::text) WHERE id=$1 AND labels IS NULL", in.ID, in.Value)
	case rights.Dictionary && in.Action == "alias" && in.Kind == "subject" && in.University != "" && searchtext.TokenKey(in.ID) != "" && strings.TrimSpace(in.Value) != "" && len([]rune(searchtext.TokenKey(in.ID))) <= 100 && len([]rune(strings.TrimSpace(in.Value))) <= 512:
		result, err = tx.ExecContext(ctx, `INSERT INTO ai_subject_aliases(university_id,alias,value)
			SELECT id,$2,$3 FROM universities WHERE id=$1
			ON CONFLICT(university_id,alias) DO UPDATE SET value=excluded.value`, in.University, searchtext.TokenKey(in.ID), strings.TrimSpace(in.Value))
	case rights.Dictionary && in.Action == "remove_alias" && in.University != "":
		result, err = tx.ExecContext(ctx, "DELETE FROM ai_subject_aliases WHERE university_id=$1 AND alias=$2", in.University, in.ID)
	case rights.Dictionary && in.University == "" && (in.Kind == "subject" || in.Kind == "university") && in.Action == "alias" && strings.TrimSpace(in.Value) != "" && searchtext.Normalize(in.ID) != "":
		result, err = tx.ExecContext(ctx, "INSERT INTO ai_dictionary(alias,value,kind) VALUES($1,$2,$3) ON CONFLICT(alias) DO UPDATE SET value=$2,kind=$3", searchtext.Normalize(in.ID), strings.TrimSpace(in.Value), in.Kind)
	case rights.Dictionary && in.Action == "remove_alias" && in.University == "":
		result, err = tx.ExecContext(ctx, "DELETE FROM ai_dictionary WHERE alias=$1", in.ID)
	default:
		writeAPIError(w, 403, "Действие недоступно")
		return
	}
	if err != nil {
		s.personalError(w, err)
		return
	}
	n, err := result.RowsAffected()
	if err != nil || n != 1 {
		if in.Action == "toggle" || in.Action == "settings" {
			writeAPIError(w, 409, "Настройки уже изменились. Обновите данные.")
			return
		}
		writeAPIError(w, 409, "Данные изменились или версия не прошла обязательные проверки")
		return
	}
	if _, err = tx.ExecContext(ctx, "INSERT INTO ai_events(actor,action,object_id) VALUES($1,$2,$3)", user.ID, in.Action, in.ID); err != nil {
		s.personalError(w, err)
		return
	}
	if err = tx.Commit(); err != nil {
		s.personalError(w, err)
		return
	}
	writeJSON(w, 200, map[string]bool{"ok": true})
}

func validLabel(v string) bool {
	switch v {
	case "unknown", "schedule.day", "schedule.first", "schedule.last", "schedule.span", "schedule.count", "schedule.gaps", "schedule.lunch", "next_lesson.current", "next_lesson.next":
		return true
	}
	return false
}
