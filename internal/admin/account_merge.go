package admin

import (
	"context"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/jmoiron/sqlx"
)

func clearAccess(ctx context.Context, tx *sqlx.Tx, a accountInfo) error {
	for _, query := range []string{"DELETE FROM ai_pending WHERE account_id=$1", "DELETE FROM ai_receipts WHERE account_id=$1", "DELETE FROM ai_dialogs WHERE account_id=$1", "DELETE FROM scheduler_access WHERE account_id=$1 OR peer=$1", "UPDATE scheduler_accounts SET revision=revision+1 WHERE id=$1"} {
		if _, err := tx.ExecContext(ctx, query, a.ID); err != nil {
			return err
		}
	}
	if _, err := tx.ExecContext(ctx, "DELETE FROM personal_sessions WHERE user_id=$1", a.Owner); err != nil {
		return err
	}
	if a.Max != "" {
		for _, q := range []string{"DELETE FROM max_profiles WHERE user_id=$1", "DELETE FROM max_inbox WHERE user_id=$1"} {
			if _, err := tx.ExecContext(ctx, q, a.Max); err != nil {
				return err
			}
		}
	}
	return nil
}

func disconnectMax(ctx context.Context, tx *sqlx.Tx, a accountInfo) error {
	if _, err := tx.ExecContext(ctx, "DELETE FROM max_delivery_settings WHERE max_id=$1", a.Max); err != nil {
		return err
	}
	_, err := tx.ExecContext(ctx, "UPDATE scheduler_accounts SET max_id=NULL WHERE id=$1", a.ID)
	return err
}

func swapOwner(ctx context.Context, tx *sqlx.Tx, old, dest accountInfo) error {
	if _, err := tx.ExecContext(ctx, "DELETE FROM scheduler_accounts WHERE id=$1", dest.ID); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, "UPDATE scheduler_accounts SET owner_id=$1 WHERE id=$2", dest.Owner, old.ID); err != nil {
		return err
	}
	if old.telegram() {
		_, err := tx.ExecContext(ctx, "INSERT INTO scheduler_accounts(owner_id) VALUES($1)", old.Owner)
		return err
	}
	return nil
}

func movePersonal(ctx context.Context, tx *sqlx.Tx, src, dst accountInfo, group, teacher, role string, drop []string) error {
	for _, id := range drop {
		if _, err := tx.ExecContext(ctx, "DELETE FROM personal_schedule_overrides WHERE id=$1 AND user_id IN ($2,$3)", id, src.Owner, dst.Owner); err != nil {
			return err
		}
	}
	if _, err := tx.ExecContext(ctx, `UPDATE users SET default_group_id=NULL,teacher_id=NULL,role='student',daily_enabled=false,reminder_enabled=false,daily_setup='choice',updated_at=now() WHERE id=$1`, src.Owner); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, `DELETE FROM subscriptions s USING subscriptions d WHERE s.user_id=$1 AND d.user_id=$2 AND s.object_type=d.object_type AND s.object_id=d.object_id`, src.Owner, dst.Owner); err != nil {
		return err
	}
	for _, q := range []string{"UPDATE subscriptions SET user_id=$2 WHERE user_id=$1", "UPDATE personal_notes SET user_id=$2 WHERE user_id=$1", "UPDATE personal_schedule_overrides SET user_id=$2 WHERE user_id=$1"} {
		if _, err := tx.ExecContext(ctx, q, src.Owner, dst.Owner); err != nil {
			return err
		}
	}
	_, err := tx.ExecContext(ctx, `UPDATE users SET default_group_id=NULLIF($2,''),teacher_id=NULLIF($3,''),role=$4,daily_setup='done',updated_at=now() WHERE id=$1`, dst.Owner, group, teacher, role)
	return err
}

func mergeAccounts(ctx context.Context, tx *sqlx.Tx, a, b accountInfo, channel string, restore bool, choose map[string]bool) (accessResult, error) {
	var empty accessResult
	if a.telegram() && a.Max != "" || !restore && (b.telegram() || channel != "telegram") {
		return empty, ErrForbidden
	}
	group, teacher, role := a.GroupID, a.Teacher, a.Role
	if group == "" || b.GroupID != "" && choose["group"] {
		group = b.GroupID
	}
	if teacher == "" || b.Teacher != "" && choose["teacher"] {
		teacher = b.Teacher
	}
	if choose["role"] || a.GroupID == "" && a.Teacher == "" {
		role = b.Role
	}
	if role == "teacher" && teacher == "" || role == "student" && group == "" && teacher != "" {
		return empty, ErrForbidden
	}
	clashes, err := overlaps(ctx, tx, a.Owner, b.Owner)
	if err != nil {
		return empty, err
	}
	var drop []string
	for _, c := range clashes {
		if choose[c.First] {
			drop = append(drop, c.First)
		} else {
			drop = append(drop, c.Second)
		}
	}
	if err = clearAccess(ctx, tx, a); err != nil {
		return empty, err
	}
	if err = clearAccess(ctx, tx, b); err != nil {
		return empty, err
	}
	survivor := a.ID
	if restore {
		survivor = b.ID
	}
	if restore && channel == "telegram" {
		if err = movePersonal(ctx, tx, b, a, group, teacher, role, drop); err != nil {
			return empty, err
		}
		if err = swapOwner(ctx, tx, b, a); err != nil {
			return empty, err
		}
	} else {
		dst, src := a, b
		if restore {
			dst, src = b, a
		}
		if src.Max == "" {
			return empty, ErrForbidden
		}
		if dst.Max != "" {
			if err = disconnectMax(ctx, tx, dst); err != nil {
				return empty, err
			}
		}
		if err = movePersonal(ctx, tx, src, dst, group, teacher, role, drop); err != nil {
			return empty, err
		}
		var daily *string
		var reminder *int
		var since time.Time
		if err = tx.QueryRowContext(ctx, "SELECT daily_time::text,reminder_minutes,since_at FROM max_delivery_settings WHERE max_id=$1 FOR UPDATE", src.Max).Scan(&daily, &reminder, &since); err != nil {
			return empty, err
		}
		if _, err = tx.ExecContext(ctx, "DELETE FROM scheduler_accounts WHERE id=$1", src.ID); err != nil {
			return empty, err
		}
		if _, err = tx.ExecContext(ctx, "UPDATE scheduler_accounts SET max_id=$2 WHERE id=$1", dst.ID, src.Max); err != nil {
			return empty, err
		}
		if _, err = tx.ExecContext(ctx, "INSERT INTO max_delivery_settings(max_id,daily_time,reminder_minutes,since_at) VALUES($1,$2::time,$3,$4)", src.Max, daily, reminder, since); err != nil {
			return empty, err
		}
	}
	out := accessResult{Message: "Профили объединены. Откройте /start для обновления расписания."}
	if restore {
		out.Message = "Доступ восстановлен. Сохраните новый резервный код."
		out.Code = assistant.AccessSecret()
		if _, err = tx.ExecContext(ctx, "UPDATE scheduler_accounts SET recovery_hash=$2 WHERE id=$1", survivor, assistant.AccessHash(out.Code)); err != nil {
			return empty, err
		}
	}
	return out, nil
}
