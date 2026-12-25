package maxbot

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
)

func (b *Bot) Run(ctx context.Context) {
	go b.deliver(ctx)
	ticker := time.NewTicker(550 * time.Millisecond)
	defer ticker.Stop()
	cleanup := time.NewTicker(time.Hour)
	defer cleanup.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-cleanup.C:
			if _, err := b.scope.DB.ExecContext(ctx, "DELETE FROM max_inbox WHERE created_at<NOW()-interval '48 hours'; DELETE FROM scheduler_access WHERE expires_at<=now()"); err != nil {
				slog.Warn("MAX cleanup failed")
			}
		case <-ticker.C:
			work, cancel := context.WithTimeout(ctx, 20*time.Second)
			err := b.process(work)
			cancel()
			if err != nil && ctx.Err() == nil {
				slog.Warn("MAX update processing failed")
				ticker.Reset(5 * time.Second)
			} else {
				ticker.Reset(550 * time.Millisecond)
			}
		}
	}
}

func (b *Bot) process(ctx context.Context) error {
	var id, input, response string
	var user int64
	var attempts int
	err := b.scope.DB.QueryRowContext(ctx, `
		WITH job AS (
			SELECT i.id FROM max_inbox i
			JOIN messenger_settings m ON m.channel='max' AND m.enabled
			WHERE i.finished_at IS NULL AND i.next_at<=NOW()
			  AND NOT EXISTS (
				SELECT 1 FROM max_inbox p WHERE p.user_id=i.user_id
					AND p.finished_at IS NULL AND (p.created_at,p.id)<(i.created_at,i.id)
			  )
			ORDER BY i.created_at,i.id LIMIT 1 FOR UPDATE OF i SKIP LOCKED
		)
		UPDATE max_inbox i SET next_at=NOW()+interval '30 seconds',attempts=attempts+1
		FROM job WHERE i.id=job.id AND i.finished_at IS NULL
		RETURNING i.id,i.user_id,i.payload,COALESCE(i.response,''),i.attempts`).Scan(&id, &user, &input, &response, &attempts)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if attempts > 6 {
		_, err = b.scope.DB.ExecContext(ctx, "UPDATE max_inbox SET finished_at=NOW(),response=NULL,payload='' WHERE id=$1", id)
		return err
	}
	if response == "" {
		var state profile
		var data []byte
		err = b.scope.DB.GetContext(ctx, &data, "SELECT state FROM max_profiles WHERE user_id=$1", user)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if len(data) > 0 {
			if err = json.Unmarshal(data, &state); err != nil {
				return err
			}
		}
		response, err = b.interact(ctx, id, user, &state, input)
		if err != nil {
			return err
		}
		if err = b.saveReply(ctx, id, user, attempts, state, response); err != nil {
			return err
		}
	}
	var valid bool
	err = b.scope.DB.GetContext(ctx, &valid, `SELECT EXISTS(SELECT 1 FROM max_inbox i JOIN messenger_settings m ON m.channel='max' AND m.enabled WHERE i.id=$1 AND i.finished_at IS NULL AND i.attempts=$2)`, id, attempts)
	if err != nil || !valid {
		return err
	}
	var status int
	var sendErr error
	for _, part := range assistant.Parts(response) {
		status, sendErr = b.post(ctx, fmt.Sprintf("/messages?user_id=%d", user), map[string]string{"text": part})
		if sendErr != nil {
			break
		}
	}
	if sendErr != nil {
		slog.Warn("MAX delivery failed", "status", status, "attempt", attempts)
		if attempts < 6 && (status == 0 || status == 429 || status >= 500) {
			_, err = b.scope.DB.ExecContext(ctx, "UPDATE max_inbox SET next_at=NOW()+$2*interval '1 second' WHERE id=$1", id, 5<<attempts)
			return err
		}
	}
	_, err = b.scope.DB.ExecContext(ctx, "UPDATE max_inbox SET finished_at=NOW(),response=NULL WHERE id=$1", id)
	return err
}

func (b *Bot) saveReply(ctx context.Context, id string, user int64, attempts int, state profile, response string) error {
	tx, err := b.scope.DB.BeginTxx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	result, err := tx.ExecContext(ctx, `UPDATE max_inbox SET payload='',response=$2 WHERE id=$1 AND finished_at IS NULL AND attempts=$3`, id, response, attempts)
	if err != nil {
		return err
	}
	count, err := result.RowsAffected()
	if err != nil || count == 0 {
		return err
	}
	if state.Stage == "" {
		_, err = tx.ExecContext(ctx, "DELETE FROM max_profiles WHERE user_id=$1", user)
	} else {
		data, encodeErr := json.Marshal(state)
		if encodeErr != nil {
			return encodeErr
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO max_profiles(user_id,state) VALUES($1,$2)
 ON CONFLICT(user_id) DO UPDATE SET state=EXCLUDED.state,updated_at=NOW()`, user, data)
	}
	if err != nil {
		return err
	}
	return tx.Commit()
}
