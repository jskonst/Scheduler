package admin

import (
	"context"
	"database/sql"

	"github.com/jmoiron/sqlx"
)

func (in manageAI) validSettings() bool {
	if in.Action == "toggle" {
		return in.Enabled != nil && in.Version > 0 && (in.Surface == "all" || in.Surface == "telegram" || in.Surface == "max" || in.Surface == "mini" || in.Surface == "auto_training")
	}
	return in.Surface == "" && in.Threshold >= 1 && in.Threshold <= 1000000 && in.Interval >= 1 && in.Interval <= 3650 && (in.Version > 0 || in.Version == 0 && in.Enabled != nil && in.AutoTraining == nil)
}

func (in manageAI) updateSettings(ctx context.Context, tx *sqlx.Tx) (sql.Result, error) {
	if _, err := tx.ExecContext(ctx, "SELECT pg_advisory_xact_lock(hashtext('scheduler_ai_settings'))"); err != nil {
		return nil, err
	}
	var result sql.Result
	var err error
	if in.Action == "toggle" {
		result, err = tx.ExecContext(ctx, `UPDATE ai_settings SET
   enabled=CASE WHEN $1='all' THEN $2 ELSE enabled END,
   telegram_enabled=CASE WHEN $1='telegram' THEN $2 ELSE telegram_enabled END,
   max_enabled=CASE WHEN $1='max' THEN $2 ELSE max_enabled END,
   mini_enabled=CASE WHEN $1='mini' THEN $2 ELSE mini_enabled END,
   auto_training=CASE WHEN $1='auto_training' THEN $2 ELSE auto_training END,
   version=version+1 WHERE version=$3`, in.Surface, *in.Enabled, in.Version)
	} else {
		result, err = tx.ExecContext(ctx, `UPDATE ai_settings SET threshold=$1,interval_days=$2,
   auto_training=coalesce($3,auto_training),enabled=coalesce($4,enabled),version=version+1
   WHERE version=$5 OR $5=0`, in.Threshold, in.Interval, in.AutoTraining, in.Enabled, in.Version)
	}
	if err != nil {
		return nil, err
	}
	if n, err := result.RowsAffected(); err != nil || n != 1 {
		return result, err
	}
	if in.Enabled != nil && !*in.Enabled && in.Surface != "auto_training" {
		_, err = tx.ExecContext(ctx, `DELETE FROM ai_pending WHERE ($1 IN ('all','') OR surface=$1) AND proposal->>'Consent' IS NULL`, in.Surface)
	}
	return result, err
}
