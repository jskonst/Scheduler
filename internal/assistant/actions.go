package assistant

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
	support "github.com/J0es1ick/Scheduler/internal/repository/support"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/service"
	"github.com/google/uuid"
	"github.com/jmoiron/sqlx"
)

type proposal struct {
	Stamp, University, Publication, Group, Teacher, Support, Summary string
	Primary                                                          bool
	Daily                                                            *string
	Reminder, Subgroup                                               *int
	Consent                                                          *bool
	Change                                                           *service.PersonalChangeInput
	Note                                                             *service.PersonalNoteInput
	RemoveChange, RemoveNote                                         bool
}

func (p *proposal) sections() []string {
	var result []string
	if p.Group != "" || p.Teacher != "" || p.Subgroup != nil {
		result = append(result, "profile", "schedule")
	}
	if p.Daily != nil || p.Reminder != nil {
		result = append(result, "notifications")
	}
	if p.Change != nil {
		result = append(result, "schedule")
	}
	if p.Note != nil {
		result = append(result, "notes")
	}
	if p.Support != "" {
		result = append(result, "support")
	}
	if p.Consent != nil {
		result = append(result, "privacy")
	}
	return result
}

func (t *turn) propose(p *proposal, confirm bool) Result {
	t.next = p
	if confirm {
		return say(p.Summary + "\n\nПодтвердить изменения? Ответьте «Подтвердить» или «Отмена».")
	}
	t.execute = true
	t.reset = p.Primary || p.Teacher != ""
	return Result{Text: "Готово. " + p.Summary, Changed: p.sections()}
}

func (t *turn) prepare(ctx context.Context) error {
	p := t.next
	if p.Change != nil && !p.RemoveChange {
		item, err := t.schedule.PreparePersonalChange(ctx, t.acct.Owner, *p.Change)
		if err != nil {
			return err
		}
		t.prepared = item
	}
	if p.Note != nil && !p.RemoveNote {
		item, err := t.schedule.PreparePersonalNote(ctx, t.acct.Owner, *p.Note)
		if err != nil {
			return err
		}
		t.note = item
	}
	return nil
}

func (t *turn) apply(ctx context.Context, tx *sqlx.Tx) error {
	p := t.next
	owner := t.acct.Owner
	if p.Consent != nil {
		_, err := tx.ExecContext(ctx, "UPDATE scheduler_accounts SET training_consent=$2 WHERE id=$1", t.acct.ID, *p.Consent)
		return err
	}
	if p.University == "" {
		return ErrInvalid
	}
	var valid bool
	if err := tx.GetContext(ctx, &valid, `SELECT EXISTS(SELECT 1 FROM messenger_catalog mc JOIN universities u ON u.id=mc.university_id WHERE u.is_active AND mc.channel=$1 AND u.id=$2)`, t.channel, p.University); err != nil {
		return err
	}
	if !valid {
		return repository.ErrPersonalConflict
	}
	if p.Change != nil || p.Note != nil || p.Teacher != "" || p.Support != "" {
		if err := repository.CheckPersonalPublication(ctx, tx, p.University, p.Publication); err != nil {
			return err
		}
	}
	if p.Support != "" {
		return support.CreateTx(ctx, tx, uuid.NewString(), owner, domain.SupportRequestUpdateExisting, p.Support)
	}
	if p.Teacher != "" {
		var id string
		if err := tx.GetContext(ctx, &id, `INSERT INTO teachers(id,university_id,name,name_key) VALUES($1,$2,$3,$4) ON CONFLICT(university_id,name_key) DO UPDATE SET name=EXCLUDED.name RETURNING id`, uuid.NewString(), p.University, p.Teacher, searchtext.TokenKey(p.Teacher)); err != nil {
			return err
		}
		if _, err := tx.ExecContext(ctx, "UPDATE users SET role='teacher',teacher_id=$2,updated_at=now() WHERE id=$1", owner, id); err != nil {
			return err
		}
	}
	if p.Group != "" {
		if !p.Primary && t.acct.Role != "student" {
			return ErrInvalid
		}
		if err := tx.GetContext(ctx, &valid, "SELECT is_active AND university_id=$2 FROM groups WHERE id=$1", p.Group, p.University); err != nil {
			return err
		}
		if !valid {
			return repository.ErrPersonalConflict
		}
		if _, err := tx.ExecContext(ctx, `INSERT INTO subscriptions(id,user_id,object_type,object_id) VALUES($1,$2,'group',$3) ON CONFLICT DO NOTHING`, uuid.NewString(), owner, p.Group); err != nil {
			return err
		}
		if p.Primary {
			if _, err := tx.ExecContext(ctx, "UPDATE users SET role='student',default_group_id=$2,updated_at=now() WHERE id=$1", owner, p.Group); err != nil {
				return err
			}
		}
	}
	if p.Subgroup != nil {
		if t.acct.Role != "student" {
			return ErrInvalid
		}
		if err := one(ctx, tx, "UPDATE subscriptions SET subgroup=$3,updated_at=now() WHERE user_id=$1 AND object_id=$2 AND object_type='group'", owner, t.acct.Target, *p.Subgroup); err != nil {
			return err
		}
	}
	if p.Daily != nil || p.Reminder != nil {
		if t.channel == "max" {
			if err := one(ctx, tx, `UPDATE max_delivery_settings SET daily_time=CASE WHEN $2::text IS NULL THEN daily_time ELSE NULLIF($2,'')::time END, reminder_minutes=CASE WHEN $3::int IS NULL THEN reminder_minutes ELSE NULLIF($3,0) END,since_at=clock_timestamp() WHERE max_id=$1`, t.User, p.Daily, p.Reminder); err != nil {
				return err
			}
		} else {
			if err := one(ctx, tx, `UPDATE users SET daily_enabled=COALESCE($2::text<>'',daily_enabled),daily_time=COALESCE(NULLIF($2,'')::time,daily_time),daily_setup=CASE WHEN $2 IS NULL THEN daily_setup ELSE 'done' END,reminder_enabled=COALESCE($3::int>0,reminder_enabled),reminder_minutes=COALESCE(NULLIF($3,0),reminder_minutes),updated_at=NOW() WHERE id=$1`, owner, p.Daily, p.Reminder); err != nil {
				return err
			}
		}
	}
	if c := p.Change; c != nil {
		if p.RemoveChange {
			if err := one(ctx, tx, "DELETE FROM personal_schedule_overrides WHERE user_id=$1 AND id=$2 AND version=$3", owner, c.ID, c.Version); err != nil {
				return err
			}
		} else if _, err := repository.SaveChangeTx(ctx, tx, t.prepared.PersonalOverride, c.Version, p.Publication); err != nil {
			return err
		}
	}
	if n := p.Note; n != nil {
		if p.RemoveNote {
			return one(ctx, tx, "DELETE FROM personal_notes WHERE user_id=$1 AND id=$2 AND version=$3", owner, n.ID, n.Version)
		}
		_, err := repository.SaveNoteTx(ctx, tx, *t.note, n.Version, n.Rebind)
		return err
	}
	return nil
}

func one(ctx context.Context, tx *sqlx.Tx, query string, args ...any) error {
	r, err := tx.ExecContext(ctx, query, args...)
	if err != nil {
		return err
	}
	n, err := r.RowsAffected()
	if err == nil && n != 1 {
		return repository.ErrPersonalConflict
	}
	return err
}

func (t *turn) confirm(ctx context.Context) (Result, error) {
	p := t.pending
	if p == nil || t.Ticket != "" && t.ticket != t.Ticket || t.Surface == "mini" && t.Ticket == "" {
		return say("Нет действующего подтверждения в этом чате."), nil
	}
	if p.Stamp != t.acct.Stamp {
		return say("Настройки изменились. Повторите запрос, чтобы проверить новые значения."), nil
	}
	if p.Teacher != "" {
		names, err := t.schedule.FindTeachers(ctx, p.University, p.Teacher)
		if err != nil {
			return Result{}, err
		}
		found := false
		for _, name := range names {
			if name == p.Teacher {
				found = true
			}
		}
		if !found {
			return say("Преподаватель больше не найден. Повторите поиск."), nil
		}
	}
	if p.University != "" {
		ok, err := t.scope.Allows(ctx, p.University)
		if err != nil {
			return Result{}, err
		}
		if !ok {
			return say(restricted), nil
		}
	}
	result := t.propose(p, false)
	if p.Support != "" {
		result.Text = "Обращение отправлено в поддержку."
	}
	return result, nil
}

func (t *turn) resolveError(err error) (Result, error) {
	if errors.Is(err, support.ErrSupportRequestBlocked) || errors.Is(err, support.ErrSupportRequestLimit) {
		return say("Обращение не отправлено. Проверьте доступ к поддержке и число открытых обращений."), nil
	}
	return Result{}, err
}

func clockText(value string) string {
	v := strings.ToLower(strings.TrimSpace(value))
	for _, format := range []string{"15:04", "15.04"} {
		if tm, err := time.Parse(format, v); err == nil {
			return tm.Format("15:04")
		}
	}
	v = strings.TrimSpace(strings.TrimSuffix(strings.TrimPrefix(v, "в "), " утра"))
	for i, s := range strings.Fields("ноль час два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать") {
		if v == s {
			return fmt.Sprintf("%02d:00", i)
		}
	}
	return ""
}
