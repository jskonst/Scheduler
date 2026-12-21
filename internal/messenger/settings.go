package messenger

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jmoiron/sqlx"
)

const Telegram = "telegram"
const Max = "max"

var ErrInvalid = errors.New("invalid messenger settings")
var ErrConflict = errors.New("settings changed")

type Settings struct {
	Channel string   `json:"channel"`
	Enabled bool     `json:"enabled"`
	All     bool     `json:"all_universities"`
	IDs     []string `json:"university_ids"`
	Version int64    `json:"version"`
}

type Scope struct {
	DB      *sqlx.DB
	Channel string
}

func (s Scope) Enabled(ctx context.Context) (bool, error) {
	var enabled bool
	err := s.DB.GetContext(ctx, &enabled, "SELECT enabled FROM messenger_settings WHERE channel=$1", s.Channel)
	return enabled, err
}

func (s Scope) Allows(ctx context.Context, university string) (bool, error) {
	if s.DB == nil && s.Channel == "" {
		return true, nil
	}
	var ok bool
	err := s.DB.GetContext(ctx, &ok, "SELECT EXISTS (SELECT 1 FROM messenger_catalog WHERE channel=$1 AND university_id=$2)", s.Channel, university)
	return ok, err
}

func (s Scope) Read(ctx context.Context) (Settings, error) {
	item := Settings{Channel: s.Channel}
	var ids []byte
	err := s.DB.QueryRowContext(ctx, `SELECT enabled, all_universities, version,
 COALESCE((SELECT json_agg(university_id ORDER BY university_id) FROM messenger_universities WHERE channel=$1),'[]')
 FROM messenger_settings WHERE channel=$1`, s.Channel).Scan(&item.Enabled, &item.All, &item.Version, &ids)
	if err == nil {
		err = json.Unmarshal(ids, &item.IDs)
	}
	return item, err
}

func (m Settings) Includes(id string) bool {
	if !m.Enabled {
		return false
	}
	if m.All {
		return true
	}
	for _, candidate := range m.IDs {
		if candidate == id {
			return true
		}
	}
	return false
}

func (m Settings) Validate() error {
	if (m.Channel != Telegram && m.Channel != Max) || m.Version < 1 || (m.All && len(m.IDs) > 0) || (m.Enabled && !m.All && len(m.IDs) == 0) {
		return ErrInvalid
	}
	seen := map[string]bool{}
	for _, id := range m.IDs {
		if strings.TrimSpace(id) == "" || seen[id] {
			return ErrInvalid
		}
		seen[id] = true
	}
	return nil
}

func Save(ctx context.Context, db *sqlx.DB, item Settings) (Settings, error) {
	if err := item.Validate(); err != nil {
		return Settings{}, err
	}
	tx, err := db.BeginTxx(ctx, nil)
	if err != nil {
		return Settings{}, err
	}
	defer tx.Rollback()
	err = tx.QueryRowContext(ctx, `UPDATE messenger_settings SET enabled=$2,all_universities=$3,version=version+1,updated_at=NOW() WHERE channel=$1 AND version=$4 RETURNING version`, item.Channel, item.Enabled, item.All, item.Version).Scan(&item.Version)
	if errors.Is(err, sql.ErrNoRows) {
		return Settings{}, ErrConflict
	}
	if err != nil {
		return Settings{}, err
	}
	if _, err = tx.ExecContext(ctx, "DELETE FROM messenger_universities WHERE channel=$1", item.Channel); err != nil {
		return Settings{}, err
	}
	if len(item.IDs) > 0 {
		ids, err := json.Marshal(item.IDs)
		if err != nil {
			return Settings{}, err
		}
		res, err := tx.ExecContext(ctx, `INSERT INTO messenger_universities(channel, university_id)
   SELECT $1,id FROM universities WHERE id IN (SELECT jsonb_array_elements_text($2::jsonb))`, item.Channel, ids)
		if err != nil {
			return Settings{}, err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return Settings{}, err
		}
		if n != int64(len(item.IDs)) {
			return Settings{}, ErrInvalid
		}
	}
	if item.Channel == Max {
		if _, err = tx.ExecContext(ctx, "UPDATE max_inbox SET finished_at=NOW(),payload='',response=NULL WHERE finished_at IS NULL"); err != nil {
			return Settings{}, err
		}
	}
	if item.IDs == nil {
		item.IDs = []string{}
	}
	return item, tx.Commit()
}
