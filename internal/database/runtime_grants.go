package database

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jmoiron/sqlx"
)

func ApplyRuntimeGrants(
	ctx context.Context,
	db *sqlx.DB,
	botRole string,
	adminRole string,
	parserRole string,
	privacyRole string,
	aiRole string,
) error {
	roles := []string{botRole, adminRole, parserRole, privacyRole}
	if aiRole != "" {
		roles = append(roles, aiRole)
	}
	seen := make(map[string]struct{}, len(roles))
	for _, role := range roles {
		if role == "" {
			return fmt.Errorf("runtime roles must be nonempty and distinct")
		}
		if _, exists := seen[role]; exists {
			return fmt.Errorf("runtime roles must be nonempty and distinct")
		}
		seen[role] = struct{}{}
	}
	tx, err := db.BeginTxx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var databaseName string
	if err = tx.GetContext(ctx, &databaseName, `SELECT current_database()`); err != nil {
		return err
	}
	for _, role := range roles {
		if _, err = tx.ExecContext(ctx, "REVOKE TEMPORARY ON DATABASE "+pgx.Identifier{databaseName}.Sanitize()+" FROM "+pgx.Identifier{role}.Sanitize()); err != nil {
			return err
		}
		quoted := pgx.Identifier{role}.Sanitize()
		for _, statement := range []string{
			"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM " + quoted,
			"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM " + quoted,
			"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM " + quoted,
			"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM " + quoted,
			"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM " + quoted,
			"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM " + quoted,
			"GRANT USAGE ON SCHEMA public TO " + quoted,
		} {
			if _, err = tx.ExecContext(ctx, statement); err != nil {
				return fmt.Errorf("reset runtime privileges: %w", err)
			}
		}
		var columns []struct {
			Table  string `db:"table_name"`
			Column string `db:"column_name"`
		}
		if err = tx.SelectContext(ctx, &columns, `
			SELECT c.relname AS table_name, a.attname AS column_name
			FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
			WHERE n.nspname='public' AND a.attnum>0 AND NOT a.attisdropped AND a.attacl IS NOT NULL`); err != nil {
			return err
		}
		for _, column := range columns {
			statement := "REVOKE ALL (" + pgx.Identifier{column.Column}.Sanitize() + ") ON TABLE " + pgx.Identifier{"public", column.Table}.Sanitize() + " FROM " + quoted
			if _, err = tx.ExecContext(ctx, statement); err != nil {
				return fmt.Errorf("reset runtime column privileges: %w", err)
			}
		}
	}

	parserTables := "universities, groups, semesters, lessons, data_sources, parse_logs, parser_snapshots, parser_diagnostics, lesson_source_identities, group_source_identity_mappings, group_identity_conflicts, publication_reconciliation_queue, connector_ingestion_runs"
	readOnly := "schema_migrations, effective_lessons, public_site_statistics, public_site_universities, public_site_sources, subscription_integrity, notification_queue_eligibility"
	botRead := "universities, groups, semesters, data_sources, parse_logs, parser_snapshots, parser_diagnostics, lesson_source_identities, group_source_identity_mappings, group_identity_conflicts, publication_reconciliation_queue, connector_ingestion_runs, lesson_overrides, connector_clients, admin_audit_logs"
	aiShared := "SELECT, INSERT, UPDATE, DELETE ON ai_dialogs, ai_receipts, ai_pending, scheduler_access"
	grants := map[string][]string{
		botRole: {
			aiShared,
			"SELECT ON scheduler_accounts, ai_settings, ai_dictionary, ai_subject_aliases, max_delivery_settings",
			"UPDATE (revision,training_consent) ON scheduler_accounts",
			"SELECT, INSERT ON ai_examples, ai_contributions",
			"INSERT, DELETE ON personal_schedule_overrides, personal_notes",
			"UPDATE (patch,cancelled,lesson_id,valid_to,basis,occurrences,version,updated_at) ON personal_schedule_overrides",
			"UPDATE (body,due_date,completed,version,updated_at,role,target_id,lesson_id,lesson_date,basis) ON personal_notes",
			"SELECT ON messenger_settings, messenger_universities, messenger_catalog, telegram_delivery_scope",
			"SELECT ON " + readOnly,
			"SELECT ON " + botRead,
			"SELECT, UPDATE, DELETE ON broadcasts",
			"SELECT, UPDATE ON broadcast_attachments",
			"SELECT ON broadcast_recipients",
			"SELECT, INSERT, UPDATE, DELETE ON subscriptions, chat_schedule_profiles, notification_deliveries, bot_outbox, worker_status",
			"SELECT, INSERT ON support_requests",
			"SELECT, DELETE ON schedule_change_events",
			"SELECT ON users, teachers, schedule_profile_recipients, personal_schedule_overrides, personal_notes",
			"SELECT (user_id,name,expires_at,created_at) ON personal_sessions",
			"INSERT, UPDATE ON teachers",
			"INSERT (id, username, created_at, updated_at) ON users",
			"UPDATE (service_updates_consent, service_updates_answered_at, service_updates_prompt_delivered_at, role, teacher_id, teacher_schedule_view_format, daily_enabled, daily_time, daily_setup, daily_next_at, daily_day_offset, daily_weekdays, daily_skip_empty, notifications_paused_until, username, default_group_id, notifications_enabled, reminder_enabled, reminder_minutes, quiet_hours_enabled, quiet_hours_start, quiet_hours_end, search_schedule_view_format, telegram_menu_fingerprint, updated_at) ON users",
			"SELECT (token_hash, admin_id, name, auth_method, admin_role, expires_at, created_at, last_seen_at) ON admin_sessions",
		},
		adminRole: {
			aiShared,
			"SELECT, INSERT, UPDATE, DELETE ON scheduler_accounts, ai_permissions, ai_dictionary, ai_subject_aliases, ai_examples, ai_runs, ai_run_examples, max_delivery_settings, max_deliveries",
			"SELECT, UPDATE ON ai_settings",
			"SELECT, INSERT ON ai_events, ai_contributions",
			"INSERT ON users, teachers, support_requests",
			"UPDATE ON teachers",
			"INSERT, UPDATE ON subscriptions",
			"SELECT, UPDATE ON messenger_settings",
			"SELECT ON messenger_catalog, telegram_delivery_scope",
			"SELECT, INSERT, UPDATE, DELETE ON messenger_universities, max_profiles, max_inbox",
			"SELECT, INSERT, UPDATE, DELETE ON " + parserTables,
			"SELECT ON " + readOnly,
			"SELECT, INSERT, UPDATE, DELETE ON lesson_overrides, connector_clients, connector_request_nonces, admin_sessions, privacy_deletion_requests",
			"SELECT, UPDATE ON users",
			"SELECT, UPDATE, DELETE ON support_requests",
			"UPDATE (request_id) ON bot_outbox",
			"SELECT, INSERT, UPDATE, DELETE ON broadcasts, broadcast_attachments, broadcast_recipients",
			"SELECT ON teachers, schedule_profile_recipients",
			"SELECT, INSERT, UPDATE, DELETE ON personal_schedule_overrides, personal_sessions, personal_notes",
			"SELECT, DELETE ON subscriptions",
			"SELECT ON chat_schedule_profiles, worker_status",
			"SELECT, UPDATE ON operational_maintenance",
			"SELECT, INSERT ON schedule_change_events, notification_deliveries, bot_outbox",
			"SELECT, INSERT, DELETE ON admin_audit_logs",
		},
		parserRole: {
			"SELECT, INSERT, UPDATE, DELETE ON " + parserTables,
			"SELECT ON " + readOnly,
			"SELECT ON lesson_overrides, teachers",
			"SELECT, UPDATE ON operational_maintenance",
		},
		privacyRole: {
			"SELECT ON schema_migrations",
			"SELECT, UPDATE, DELETE ON privacy_deletion_requests",
		},
	}
	if aiRole != "" {
		grants[aiRole] = []string{
			"SELECT ON ai_settings, ai_runs, ai_run_examples, ai_contributions",
			"SELECT (id, training_consent) ON scheduler_accounts",
			"SELECT (id, phrase, labels), UPDATE (created_at) ON ai_examples",
			"INSERT ON ai_run_examples",
			"INSERT (reason, status, version, metrics, active, finished_at, published_at), UPDATE (status, started_at, finished_at, metrics, version) ON ai_runs",
			"SELECT (expires_at), DELETE ON ai_pending, ai_receipts, ai_dialogs, scheduler_access, max_deliveries",
		}
	}
	for role, statements := range grants {
		for _, grant := range statements {
			if _, err = tx.ExecContext(ctx, "GRANT "+grant+" TO "+pgx.Identifier{role}.Sanitize()); err != nil {
				return fmt.Errorf("grant runtime privileges: %w", err)
			}
		}
	}

	functions := map[string][]string{
		botRole: {
			"scheduler_lock_active_group(TEXT)",
			"scheduler_select_replacement_group(TEXT)",
			"scheduler_request_notification_cancellation(TEXT, TEXT, TEXT)",
			"scheduler_request_outbox_cancellation(TEXT, TEXT, TEXT, TEXT)",
			"scheduler_reconcile_notification_queue()",
			"enqueue_privacy_deletion(TEXT)",
		},
		adminRole: {
			"enqueue_privacy_deletion(TEXT)",
			"scheduler_request_notification_cancellation(TEXT, TEXT, TEXT)",
			"scheduler_request_outbox_cancellation(TEXT, TEXT, TEXT, TEXT)",
			"scheduler_reconcile_notification_queue()",
			"scheduler_personal_publication_changed(TEXT, TEXT[])",
			"enqueue_schedule_change(TEXT, TEXT, TEXT, TEXT)",
			"enqueue_schedule_change(TEXT,TEXT,TEXT,TEXT,JSONB)",
			"enqueue_teacher_change(TEXT,TEXT,TEXT,TEXT,JSONB)",
			"enqueue_teacher_change(TEXT, TEXT, TEXT, TEXT)",
			"enqueue_admin_alert(TEXT, TEXT)",
		},
		parserRole: {
			"scheduler_personal_publication_changed(TEXT, TEXT[])",
			"enqueue_schedule_change(TEXT, TEXT, TEXT, TEXT)",
			"enqueue_schedule_change(TEXT,TEXT,TEXT,TEXT,JSONB)",
			"enqueue_teacher_change(TEXT,TEXT,TEXT,TEXT,JSONB)",
			"enqueue_teacher_change(TEXT, TEXT, TEXT, TEXT)",
			"enqueue_admin_alert(TEXT, TEXT)",
		},
		privacyRole: {
			"execute_privacy_deletion(TEXT, TEXT)",
			"scheduler_lock_privacy_deletion_request(TEXT, TEXT)",
		},
	}
	if _, err = tx.ExecContext(ctx, "REVOKE ALL ON FUNCTION scheduler_anonymize_audit_json(JSONB, TEXT, TEXT), scheduler_profile_schedule_changed(), scheduler_notification_preferences_changed(), scheduler_personal_schedule_changed(), scheduler_service_updates_changed(), scheduler_updates_prompt_delivered(), scheduler_account_created(), scheduler_ai_forget(), scheduler_account_events() FROM PUBLIC"); err != nil {
		return fmt.Errorf("revoke public internal function privileges: %w", err)
	}
	for role, signatures := range functions {
		quoted := pgx.Identifier{role}.Sanitize()
		for _, signature := range signatures {
			if _, err = tx.ExecContext(ctx, "REVOKE ALL ON FUNCTION "+signature+" FROM PUBLIC"); err != nil {
				return fmt.Errorf("revoke public runtime function privileges: %w", err)
			}
			if _, err = tx.ExecContext(ctx, "GRANT EXECUTE ON FUNCTION "+signature+" TO "+quoted); err != nil {
				return fmt.Errorf("grant runtime function privileges: %w", err)
			}
		}
	}
	return tx.Commit()
}
