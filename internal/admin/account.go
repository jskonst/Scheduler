package admin

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/google/uuid"
	"github.com/jmoiron/sqlx"
)

type accessRequest struct {
	Token   string          `json:"token"`
	Action  string          `json:"action"`
	Code    string          `json:"code"`
	Choices map[string]bool `json:"choices"`
}

type accessResult struct {
	Message string               `json:"message"`
	Code    string               `json:"code,omitempty"`
	Actions []string             `json:"actions,omitempty"`
	Options map[string][2]string `json:"options,omitempty"`
}

type accountInfo struct {
	ID, Owner, Max, Role, GroupID, Teacher, Profile, Stamp string
}

const accountInfoSQL = `SELECT a.id::text AS id,a.owner_id AS owner,coalesce(a.max_id::text,'') AS max,u.role,coalesce(u.default_group_id,'') AS groupid,coalesce(u.teacher_id,'') AS teacher,
 concat_ws(' · ',CASE WHEN u.id LIKE 'max:%' THEN NULL ELSE 'Telegram '||u.id END,'MAX '||a.max_id,CASE u.role WHEN 'teacher' THEN 'Преподаватель' ELSE 'Студент' END,g.name,t.name,
 (SELECT count(*) FROM subscriptions WHERE user_id=u.id)||' подписок',(SELECT count(*) FROM personal_notes WHERE user_id=u.id)||' заметок',(SELECT count(*) FROM personal_schedule_overrides WHERE user_id=u.id)||' правок') AS profile,
 md5(jsonb_build_array(a.recovery_hash,a.max_id,a.owner_id,u.role,u.teacher_id,u.default_group_id,
 (SELECT jsonb_agg(to_jsonb(s) ORDER BY s.id) FROM subscriptions s WHERE user_id=u.id),
 (SELECT jsonb_agg(to_jsonb(n) ORDER BY n.id) FROM personal_notes n WHERE user_id=u.id),
 (SELECT jsonb_agg(to_jsonb(o) ORDER BY o.id) FROM personal_schedule_overrides o WHERE user_id=u.id))::text) AS stamp
 FROM scheduler_accounts a JOIN users u ON u.id=a.owner_id LEFT JOIN groups g ON g.id=u.default_group_id LEFT JOIN teachers t ON t.id=u.teacher_id
 WHERE a.id=$1 AND NOT u.bot_blocked FOR UPDATE OF a,u`

func (a accountInfo) telegram() bool { return !strings.HasPrefix(a.Owner, "max:") }

func (s *Server) handleAccount(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	var in accessRequest
	if decodeJSON(w, r, &in) != nil || len(in.Token) != 32 || len(in.Code) > 128 {
		writeAPIError(w, 400, "Некорректная ссылка")
		return
	}
	key := "account:" + s.requestIP(r)
	if ok, _ := s.logins.allowed(key, time.Now()); !ok {
		writeAPIError(w, 429, "Слишком много попыток")
		return
	}
	if (in.Action == "status" || strings.HasPrefix(in.Action, "download:")) && s.download(w, r, in) {
		return
	}
	if in.Action == "export" {
		var owner string
		if err := s.store.db.GetContext(r.Context(), &owner, `SELECT a.owner_id FROM scheduler_access s JOIN scheduler_accounts a ON a.id=s.account_id JOIN users u ON u.id=a.owner_id JOIN messenger_settings m ON m.channel=s.channel WHERE token_hash=$1 AND purpose='session' AND expires_at>now() AND NOT u.bot_blocked AND m.enabled`, assistant.AccessHash(in.Token)); err != nil {
			writeAPIError(w, 403, "Ссылка устарела")
			return
		}
		data, err := repository.NewUserRepository(s.store.db).ExportUserData(r.Context(), owner)
		if err != nil {
			s.personalError(w, err)
			return
		}
		writeJSON(w, 200, data)
		return
	}
	out, err := s.access(r.Context(), in)
	if err != nil {
		s.logins.failed(key, time.Now())
		writeAPIError(w, 409, "Ссылка или код недействительны, либо данные изменились. Откройте /account заново.")
		return
	}
	writeJSON(w, 200, out)
}

func (s *Server) download(w http.ResponseWriter, r *http.Request, in accessRequest) bool {
	var data []byte
	err := s.store.db.GetContext(r.Context(), &data, `SELECT s.state->'files' FROM scheduler_access s
	JOIN scheduler_accounts a ON a.id=s.account_id AND a.max_id::text=s.state->>'max'
	JOIN users u ON u.id=a.owner_id AND NOT u.bot_blocked
	JOIN messenger_settings m ON m.channel=s.channel AND m.enabled
	JOIN messenger_catalog mc ON mc.channel=m.channel AND mc.university_id=s.state->>'university'
	JOIN universities v ON v.id=mc.university_id AND v.is_active
	WHERE token_hash=$1 AND s.purpose='download' AND s.expires_at>now()`, assistant.AccessHash(in.Token))
	if err != nil {
		return false
	}
	var files []assistant.File
	if json.Unmarshal(data, &files) != nil {
		return false
	}
	out := accessResult{Message: "Личная ссылка на файлы расписания действует 10 минут."}
	for i, f := range files {
		action := "download:" + strconv.Itoa(i) + ":" + f.Name
		if in.Action == action {
			w.Header().Set("Content-Type", "application/octet-stream")
			w.Header().Set("Content-Disposition", "attachment; filename="+f.Name)
			_, _ = w.Write(f.Data)
			return true
		}
		out.Actions = append(out.Actions, action)
	}
	if in.Action != "status" {
		return false
	}
	writeJSON(w, 200, out)
	return true
}

func (s *Server) access(ctx context.Context, in accessRequest) (accessResult, error) {
	var empty accessResult
	tx, err := s.store.db.BeginTxx(ctx, &sql.TxOptions{Isolation: sql.LevelSerializable})
	if err != nil {
		return empty, err
	}
	defer tx.Rollback()
	hash := assistant.AccessHash(in.Token)
	var channel, account, peer, stamp string
	err = tx.QueryRowContext(ctx, `SELECT s.channel,s.account_id::text,coalesce(peer::text,''),coalesce(state->>'stamp','') FROM scheduler_access s JOIN messenger_settings m ON m.channel=s.channel AND m.enabled WHERE token_hash=$1 AND purpose='session' AND expires_at>now() AND attempts<5 FOR UPDATE OF s`, hash).Scan(&channel, &account, &peer, &stamp)
	if err != nil {
		return empty, err
	}
	var a accountInfo
	if err = tx.GetContext(ctx, &a, accountInfoSQL, account); err != nil {
		return empty, err
	}
	var enabled bool
	if err = tx.GetContext(ctx, &enabled, "SELECT bool_and(enabled) FROM messenger_settings"); err != nil {
		return empty, err
	}
	linked := a.telegram() && a.Max != ""
	out := accessResult{Message: a.Profile, Actions: []string{"backup", "recover", "export", "delete"}}
	if linked && enabled {
		out.Actions = append(out.Actions, "detach")
	}
	if !linked && enabled {
		if channel == "telegram" {
			out.Actions = append(out.Actions, "offer", "review")
		} else {
			out.Actions = append(out.Actions, "join")
		}
	}
	switch in.Action {
	case "status":
	case "backup":
		out.Code = assistant.AccessSecret()
		_, err = tx.ExecContext(ctx, "UPDATE scheduler_accounts SET recovery_hash=$2 WHERE id=$1", account, assistant.AccessHash(out.Code))
		out.Message = "Сохраните одноразовый резервный код. Предыдущий код больше не действует."
	case "offer":
		if channel != "telegram" || linked || !enabled {
			return empty, ErrForbidden
		}
		out.Code = assistant.AccessSecret()
		if _, err = tx.ExecContext(ctx, "DELETE FROM scheduler_access WHERE account_id=$1 AND purpose='offer'", account); err != nil {
			return empty, err
		}
		_, err = tx.ExecContext(ctx, "INSERT INTO scheduler_access(token_hash,account_id,purpose,channel) VALUES($1,$2,'offer','telegram')", assistant.AccessHash(out.Code), account)
		out.Message = "Введите код на странице /account в MAX. Затем вернитесь сюда и проверьте объединение. Код действует 10 минут."
	case "join", "recover":
		code := assistant.AccessHash(strings.TrimSpace(in.Code))
		if in.Action == "join" {
			if channel != "max" || linked || !enabled {
				return empty, ErrForbidden
			}
			err = tx.GetContext(ctx, &peer, `UPDATE scheduler_access SET peer=$2 WHERE token_hash=$1 AND expires_at>now() AND purpose='offer' AND peer IS NULL AND account_id<>$2 RETURNING account_id::text`, code, account)
			out = accessResult{Message: "MAX подтвердил запрос. Завершите объединение в Telegram.", Actions: []string{"cancel"}}
		} else {
			if linked {
				return empty, ErrForbidden
			}
			err = tx.GetContext(ctx, &peer, "SELECT id::text FROM scheduler_accounts WHERE recovery_hash=$1 AND id<>$2 FOR UPDATE", code, account)
		}
		if errors.Is(err, sql.ErrNoRows) {
			if _, err = tx.ExecContext(ctx, "UPDATE scheduler_access SET attempts=attempts+1 WHERE token_hash=$1", hash); err != nil {
				return empty, err
			}
			if err = tx.Commit(); err != nil {
				return empty, err
			}
			return empty, ErrForbidden
		}
		if err != nil {
			return empty, err
		}
		if in.Action == "recover" {
			return previewMerge(ctx, tx, a, peer, hash, channel, true)
		}
	case "review":
		if channel != "telegram" || linked || !enabled {
			return empty, ErrForbidden
		}
		if err = tx.GetContext(ctx, &peer, "SELECT peer::text FROM scheduler_access WHERE account_id=$1 AND purpose='offer' AND peer IS NOT NULL AND expires_at>now() FOR UPDATE", account); err != nil {
			return empty, err
		}
		return previewMerge(ctx, tx, a, peer, hash, channel, false)
	case "cancel":
		_, err = tx.ExecContext(ctx, "DELETE FROM scheduler_access WHERE (account_id=$1 OR peer=$1) AND (purpose='offer' OR peer IS NOT NULL)", account)
		out = accessResult{Message: "Отменено. Профили сохранены."}
	case "detach":
		if !linked || !enabled {
			return empty, ErrForbidden
		}
		out = accessResult{Message: "Отключить " + channel + "? Общие данные останутся в другом мессенджере.", Actions: []string{"confirm_detach", "cancel"}}
		_, err = tx.ExecContext(ctx, `UPDATE scheduler_access SET state=jsonb_build_object('stamp',$2::text) WHERE token_hash=$1`, hash, "detach"+a.Stamp)
	case "delete":
		out = accessResult{Message: a.Profile + "\nБудут удалены данные всего аккаунта в обоих мессенджерах, включая задания и личные правки. Скачайте данные перед удалением.", Actions: []string{"export", "confirm_delete", "cancel"}}
		_, err = tx.ExecContext(ctx, `UPDATE scheduler_access SET state=jsonb_build_object('stamp',$2::text) WHERE token_hash=$1`, hash, "delete"+a.Stamp)
	case "confirm_delete":
		if stamp != "delete"+a.Stamp {
			return empty, ErrForbidden
		}
		var request string
		if err = tx.GetContext(ctx, &request, `SELECT enqueue_privacy_deletion(id) FROM users WHERE id=$1 AND NOT is_admin`, a.Owner); err != nil {
			return empty, err
		}
		_, err = tx.ExecContext(ctx, "DELETE FROM scheduler_access WHERE account_id=$1", account)
		out = accessResult{Message: "Удаление поставлено в очередь."}
	case "confirm_detach":
		if !linked || !enabled || stamp != "detach"+a.Stamp {
			return empty, ErrForbidden
		}
		if channel == "max" {
			if err = disconnectMax(ctx, tx, a); err != nil {
				return empty, err
			}
		} else {
			owner := "max:" + uuid.NewString()
			if _, err = tx.ExecContext(ctx, "INSERT INTO users(id,notifications_enabled) VALUES($1,FALSE)", owner); err != nil {
				return empty, err
			}
			var dest accountInfo
			if err = tx.GetContext(ctx, &dest, "SELECT id::text AS id,owner_id AS owner FROM scheduler_accounts WHERE owner_id=$1", owner); err != nil {
				return empty, err
			}
			if err = movePersonal(ctx, tx, a, dest, a.GroupID, a.Teacher, a.Role, nil); err != nil {
				return empty, err
			}
			if err = swapOwner(ctx, tx, a, dest); err != nil {
				return empty, err
			}
		}
		if err = clearAccess(ctx, tx, a); err != nil {
			return empty, err
		}
		_, err = tx.ExecContext(ctx, "UPDATE scheduler_accounts SET recovery_hash=NULL WHERE id=$1", account)
		out = accessResult{Message: "Мессенджер отключён. Выпустите новый резервный код из оставшегося профиля."}
	case "merge", "restore":
		if peer == "" {
			return empty, ErrForbidden
		}
		var b accountInfo
		if err = tx.GetContext(ctx, &b, accountInfoSQL, peer); err != nil {
			return empty, err
		}
		restore := in.Action == "restore"
		if stamp != in.Action+a.Stamp+b.Stamp {
			return empty, ErrForbidden
		}
		if !restore {
			var valid bool
			if err = tx.GetContext(ctx, &valid, "SELECT EXISTS(SELECT 1 FROM scheduler_access WHERE purpose='offer' AND expires_at>now() AND account_id=$1 AND peer=$2)", a.ID, b.ID); err != nil || !valid || !enabled {
				return empty, ErrForbidden
			}
		}
		out, err = mergeAccounts(ctx, tx, a, b, channel, restore, in.Choices)
	default:
		return empty, ErrForbidden
	}
	if err != nil {
		return empty, err
	}
	return out, tx.Commit()
}

func previewMerge(ctx context.Context, tx *sqlx.Tx, a accountInfo, peer, hash, channel string, restore bool) (accessResult, error) {
	var b accountInfo
	if err := tx.GetContext(ctx, &b, accountInfoSQL, peer); err != nil {
		return accessResult{}, err
	}
	action := "merge"
	if restore {
		action = "restore"
	}
	result := accessResult{Message: "Ваш профиль — " + a.Profile + "\nВторой профиль — " + b.Profile + "\nПодписки и заметки объединятся. Выберите значения для совпадающих записей.", Actions: []string{action, "cancel"}, Options: map[string][2]string{}}
	if restore {
		result.Message += "\nПрежняя привязка " + channel + " будет заменена."
	}
	if a.Role != b.Role {
		result.Options["role"] = [2]string{a.Role, b.Role}
	}
	if a.GroupID != "" && b.GroupID != "" && a.GroupID != b.GroupID {
		result.Options["group"] = [2]string{a.Profile, b.Profile}
	}
	if a.Teacher != "" && b.Teacher != "" && a.Teacher != b.Teacher {
		result.Options["teacher"] = [2]string{a.Profile, b.Profile}
	}
	clashes, err := overlaps(ctx, tx, a.Owner, b.Owner)
	if err != nil {
		return accessResult{}, err
	}
	for _, c := range clashes {
		if c.L != c.R {
			result.Options[c.First] = [2]string{c.L, c.R}
		}
	}
	if _, err = tx.ExecContext(ctx, `UPDATE scheduler_access SET peer=$2,state=jsonb_build_object('stamp',$3::text) WHERE token_hash=$1`, hash, peer, action+a.Stamp+b.Stamp); err != nil {
		return accessResult{}, err
	}
	return result, tx.Commit()
}

type overlap struct{ First, Second, L, R string }

func overlaps(ctx context.Context, tx *sqlx.Tx, a, b string) ([]overlap, error) {
	var rows []overlap
	err := tx.SelectContext(ctx, &rows, `SELECT x.id AS first,y.id AS second,
 concat(x.valid_from,' ',x.basis->>'Subject',' ',CASE WHEN x.cancelled THEN 'Отмена' ELSE x.patch::text END) AS l,
 concat(y.valid_from,' ',y.basis->>'Subject',' ',CASE WHEN y.cancelled THEN 'Отмена' ELSE y.patch::text END) AS r
 FROM personal_schedule_overrides x JOIN personal_schedule_overrides y USING(role,target_id,lesson_id,scope,valid_from) WHERE x.user_id=$1 AND y.user_id=$2`, a, b)
	return rows, err
}
