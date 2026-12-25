package assistant

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/messenger"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/service"
	"github.com/google/uuid"
	"github.com/jmoiron/sqlx"
)

type Engine struct {
	DB        *sqlx.DB
	Parser    Parser
	Now       func() time.Time
	PublicURL string
}

type Input struct {
	ID      string `json:"id"`
	Text    string `json:"text"`
	Ticket  string `json:"ticket,omitempty"`
	Target  string `json:"target,omitempty"`
	Date    string `json:"date,omitempty"`
	Lesson  string `json:"lesson,omitempty"`
	Surface string `json:"-"`
	User    string `json:"-"`
}

type File struct {
	Name string
	Data []byte
}

type Result struct {
	Text       string   `json:"text"`
	Ticket     string   `json:"ticket,omitempty"`
	Changed    []string `json:"changed,omitempty"`
	Choices    []string `json:"choices,omitempty"`
	Files      []File   `json:"files,omitempty"`
	University string   `json:"-"`
}

type contextState struct {
	Day                                                             DayMemory
	Choice                                                          *choiceList
	University, Target, Lesson, Teacher, Role, Publication, Profile string
}

type account struct {
	ID, Owner, Role, Target, University, Stamp string
	Revision                                   int64
	SettingsVersion                            int64 `db:"settings_version"`
	Consent, Enabled                           bool
}

type turn struct {
	*Engine
	Input
	acct           account
	now            time.Time
	channel        string
	memory         contextState
	pending, next  *proposal
	ticket         string
	schedule       *service.ScheduleService
	scope          messenger.Scope
	prepared       *service.PreparedChange
	note           *domain.PersonalNote
	analysis       Analysis
	selected       *subjectChoice
	execute, reset bool
}

func say(text string) Result { return Result{Text: text} }

func (e *Engine) clock() time.Time {
	if e.Now != nil {
		return e.Now()
	}
	return time.Now()
}

func (e *Engine) EnsureMax(ctx context.Context, user int64) (string, error) {
	if user <= 0 {
		return "", ErrInvalid
	}
	tx, err := e.DB.BeginTxx(ctx, nil)
	if err != nil {
		return "", err
	}
	defer tx.Rollback()
	if _, err = tx.ExecContext(ctx, "SELECT pg_advisory_xact_lock(hashtext('scheduler-max:'||$1::text))", strconv.FormatInt(user, 10)); err != nil {
		return "", err
	}
	var owner string
	err = tx.GetContext(ctx, &owner, "SELECT owner_id FROM scheduler_accounts WHERE max_id=$1", user)
	if errors.Is(err, sql.ErrNoRows) {
		owner = "max:" + uuid.NewString()
		if _, err = tx.ExecContext(ctx, "INSERT INTO users(id,notifications_enabled) VALUES($1,FALSE)", owner); err != nil {
			return "", err
		}
		if _, err = tx.ExecContext(ctx, "UPDATE scheduler_accounts SET max_id=$2 WHERE owner_id=$1", owner, user); err != nil {
			return "", err
		}
		_, err = tx.ExecContext(ctx, "INSERT INTO max_delivery_settings(max_id) VALUES($1)", user)
	}
	if err != nil {
		return "", err
	}
	return owner, tx.Commit()
}

const stateQuery = `SELECT a.id::text AS id,a.owner_id AS owner,u.role,COALESCE(CASE WHEN u.role='teacher' THEN u.teacher_id ELSE u.default_group_id END,'') AS target,
 COALESCE(CASE WHEN u.role='teacher' THEN t.university_id ELSE g.university_id END,'') AS university,a.revision,a.training_consent AS consent,c.version AS settings_version,
 c.enabled AND CASE $3::text WHEN 'telegram' THEN c.telegram_enabled WHEN 'mini' THEN c.mini_enabled WHEN 'max' THEN c.max_enabled ELSE FALSE END AS enabled,
 md5(jsonb_build_array(u.role,u.teacher_id,u.default_group_id,u.daily_time,u.daily_enabled,u.reminder_enabled,u.reminder_minutes,u.daily_day_offset,u.daily_weekdays,u.daily_skip_empty,u.notifications_paused_until,u.quiet_hours_enabled,u.quiet_hours_start,u.quiet_hours_end,m.version,
 (SELECT to_jsonb(d) FROM max_delivery_settings d WHERE d.max_id=a.max_id),
 (SELECT jsonb_agg(jsonb_build_array(s.object_id,s.subgroup) ORDER BY s.id) FROM subscriptions s WHERE s.user_id=u.id),
 (SELECT jsonb_agg(jsonb_build_array(o.id,o.version,o.needs_review) ORDER BY o.id) FROM personal_schedule_overrides o WHERE o.user_id=u.id),
 (SELECT jsonb_agg(jsonb_build_array(n.id,n.version) ORDER BY n.id) FROM personal_notes n WHERE n.user_id=u.id))::text) AS stamp
 FROM scheduler_accounts a JOIN users u ON u.id=a.owner_id CROSS JOIN ai_settings c JOIN messenger_settings m ON m.channel=$1 AND m.enabled
 LEFT JOIN groups g ON g.id=u.default_group_id LEFT JOIN teachers t ON t.id=u.teacher_id
 WHERE NOT u.bot_blocked AND CASE WHEN $1='max' THEN a.max_id::text=$2 ELSE a.owner_id=$2 END`

func (e *Engine) Talk(ctx context.Context, in Input) (Result, error) {
	in.Text = strings.TrimSpace(in.Text)
	uid, err := strconv.ParseInt(in.User, 10, 64)
	if err != nil || uid <= 0 || len(in.ID) > 128 || in.ID == "" || in.Text == "" || !utf8.ValidString(in.Text) || utf8.RuneCountInString(in.Text) > 1024 || strings.ContainsRune(in.Text, 0) {
		return Result{}, ErrInvalid
	}
	t := &turn{Engine: e, Input: in, now: e.clock(), channel: messenger.Telegram}
	switch in.Surface {
	case "telegram", "mini":
	case "max":
		t.channel = messenger.Max
	default:
		return Result{}, ErrInvalid
	}
	t.scope = messenger.Scope{DB: e.DB, Channel: t.channel}
	t.schedule = service.NewScheduleService(repository.NewLessonRepository(e.DB), repository.NewSemesterRepository(e.DB), repository.NewGroupRepository(e.DB))
	t.schedule.Scope = t.scope
	if err = e.DB.GetContext(ctx, &t.acct, stateQuery, t.channel, in.User, in.Surface); err != nil {
		return Result{}, err
	}
	if !t.acct.Enabled {
		local := *e
		local.Parser = nil
		t.Engine = &local
		switch strings.ToLower(strings.Trim(in.Text, "!?. ")) {
		case "/ai":
			return say(DisabledMessage), nil
		case "/today", "/tomorrow", "/week", "/new", "/cancel", "начать заново", "сбросить контекст",
			"конфиденциальность", "/privacy", "отключить обучение", "помогать улучшать scheduler ai",
			"да", "подтверждаю", "подтвердить", "нет", "отмена", "отменить":
		default:
			if in.Surface == "mini" {
				return say(DisabledMessage), nil
			}
			return Result{}, nil
		}
	}
	var data []byte
	err = e.DB.GetContext(ctx, &data, `SELECT memory FROM ai_dialogs WHERE account_id=$1 AND expires_at>$2`, t.acct.ID, t.now)
	if err == nil {
		if err = json.Unmarshal(data, &t.memory); err != nil {
			return Result{}, err
		}
	} else if !errors.Is(err, sql.ErrNoRows) {
		return Result{}, err
	}
	if t.memory.Role != t.acct.Role || t.memory.Profile != t.acct.Target {
		t.memory = contextState{}
	}
	err = e.DB.QueryRowxContext(ctx, `SELECT ticket::text,proposal FROM ai_pending WHERE account_id=$1 AND surface=$2 AND expires_at>$3`, t.acct.ID, in.Surface, t.now).Scan(&t.ticket, &data)
	if err == nil {
		if err = json.Unmarshal(data, &t.pending); err != nil {
			return Result{}, err
		}
	} else if !errors.Is(err, sql.ErrNoRows) {
		return Result{}, err
	}
	if !t.acct.Enabled && t.pending != nil && t.pending.Consent == nil {
		t.pending = nil
	}
	if result, ok, err := t.receipt(ctx, e.DB); ok || err != nil {
		return result, err
	}
	if in.Ticket != "" && (t.pending == nil || in.Ticket != t.ticket) {
		return say("Нет действующего подтверждения в этом чате."), nil
	}
	out, err := t.respond(ctx)
	if err != nil || out.Text == "" {
		return out, err
	}
	if t.next != nil && !t.execute {
		out.Ticket = uuid.NewString()
		out.Choices = []string{"Подтвердить", "Отмена"}
		t.next.Stamp = t.acct.Stamp
	}
	if t.execute {
		if err = t.prepare(ctx); err != nil {
			return say("Не удалось проверить занятие или заметку. Обновите расписание и повторите запрос."), nil
		}
	}
	result, err := t.commit(ctx, out)
	if errors.Is(err, repository.ErrPersonalConflict) || errors.Is(err, sql.ErrNoRows) {
		return say("Данные изменились. Проверьте расписание и повторите запрос."), nil
	}
	if err != nil {
		return t.resolveError(err)
	}
	return result, nil
}

func (t *turn) receipt(ctx context.Context, db sqlx.QueryerContext) (Result, bool, error) {
	var raw []byte
	err := sqlx.GetContext(ctx, db, &raw, "SELECT result FROM ai_receipts WHERE account_id=$1 AND surface=$2 AND request_id=$3 AND expires_at>$4", t.acct.ID, t.Surface, t.ID, t.now)
	if errors.Is(err, sql.ErrNoRows) {
		return Result{}, false, nil
	}
	if err != nil {
		return Result{}, false, err
	}
	var receipt struct {
		Result
		ScopeID string
	}
	if err = json.Unmarshal(raw, &receipt); err != nil {
		return Result{}, false, err
	}
	if receipt.ScopeID != "" {
		var allowed bool
		if err = sqlx.GetContext(ctx, db, &allowed, "SELECT EXISTS(SELECT 1 FROM messenger_catalog WHERE university_id=$1 AND channel=$2)", receipt.ScopeID, t.channel); err != nil {
			return Result{}, false, err
		}
		if !allowed {
			return say(restricted), true, nil
		}
	}
	return receipt.Result, true, nil
}

func (t *turn) commit(ctx context.Context, out Result) (Result, error) {
	tx, err := t.DB.BeginTxx(ctx, nil)
	if err != nil {
		return Result{}, err
	}
	defer tx.Rollback()
	var current account
	if _, err = tx.ExecContext(ctx, "SELECT pg_advisory_xact_lock_shared(hashtext('scheduler_ai_settings'))"); err != nil {
		return Result{}, err
	}
	if err = tx.GetContext(ctx, &current, stateQuery+" FOR UPDATE OF a,u", t.channel, t.User, t.Surface); err != nil {
		return Result{}, err
	}
	if r, ok, err := t.receipt(ctx, tx); ok || err != nil {
		return r, err
	}
	if current != t.acct {
		return Result{}, repository.ErrPersonalConflict
	}
	if _, err = tx.ExecContext(ctx, "UPDATE scheduler_accounts SET revision=revision+1 WHERE id=$1", t.acct.ID); err != nil {
		return Result{}, err
	}
	if t.execute {
		if t.next.Stamp != "" && t.next.Stamp != current.Stamp {
			return Result{}, repository.ErrPersonalConflict
		}
		if err = t.apply(ctx, tx); err != nil {
			return Result{}, err
		}
	}
	if _, err = tx.ExecContext(ctx, "DELETE FROM ai_pending WHERE account_id=$1 AND (surface=$2 OR $3)", current.ID, t.Surface, t.reset); err != nil {
		return Result{}, err
	}
	if out.Ticket != "" {
		data, err := json.Marshal(t.next)
		if err != nil {
			return Result{}, err
		}
		if _, err = tx.ExecContext(ctx, "INSERT INTO ai_pending(account_id,surface,ticket,proposal,expires_at) VALUES($1,$2,$3,$4,$5)", current.ID, t.Surface, out.Ticket, data, t.now.Add(10*time.Minute)); err != nil {
			return Result{}, err
		}
	}
	if t.reset {
		if _, err = tx.ExecContext(ctx, "DELETE FROM ai_dialogs WHERE account_id=$1", current.ID); err != nil {
			return Result{}, err
		}
	} else {
		t.memory.Role = current.Role
		t.memory.Profile = current.Target
		if !t.memory.Day.At.IsZero() {
			t.memory.Day.At = t.now
		}
		data, err := json.Marshal(t.memory)
		if err != nil {
			return Result{}, err
		}
		if _, err = tx.ExecContext(ctx, `INSERT INTO ai_dialogs VALUES($1,$2,$3) ON CONFLICT(account_id) DO UPDATE SET memory=EXCLUDED.memory,expires_at=EXCLUDED.expires_at`, current.ID, data, t.now.Add(conversationTTL)); err != nil {
			return Result{}, err
		}
	}
	if t.execute || out.Ticket != "" {
		data, err := json.Marshal(struct {
			Result
			ScopeID string
		}{out, t.next.University})
		if err != nil {
			return Result{}, err
		}
		if _, err = tx.ExecContext(ctx, `INSERT INTO ai_receipts VALUES($1,$2,$3,$4,$5) ON CONFLICT(account_id,surface,request_id) DO UPDATE SET result=excluded.result,expires_at=excluded.expires_at`, current.ID, t.Surface, t.ID, data, t.now.Add(24*time.Hour)); err != nil {
			return Result{}, err
		}
	}
	if t.acct.Enabled {
		if err = t.sample(ctx, tx); err != nil {
			return Result{}, fmt.Errorf("sample: %w", err)
		}
	}
	return out, tx.Commit()
}
