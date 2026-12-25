package repository

import (
	"context"
	"database/sql"
	"fmt"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/jmoiron/sqlx"
)

type UniversityRepository struct {
	db *sqlx.DB
}

const universityColumns = `id, name, COALESCE(full_name,'') AS full_name, COALESCE(schedule_url,'') AS schedule_url, timezone, locale,
	first_weekday, academic_week_anchor, is_active, created_at, updated_at`

func NewUniversityRepository(db *sqlx.DB) *UniversityRepository {
	return &UniversityRepository{db: db}
}

func (r *UniversityRepository) CreateUniversity(ctx context.Context, id string, name string, fullName string, scheduleURL string, isActive bool) (string, error) {
	createdAt := time.Now()
	updatedAt := time.Now()
	query := `INSERT INTO universities (id, name, full_name, schedule_url, is_active, created_at, updated_at) VALUES ($1, $2, $3, $4, $5, $6, $7)`
	_, err := r.db.ExecContext(ctx, query, id, name, fullName, scheduleURL, isActive, createdAt, updatedAt)
	if err != nil {
		return "", fmt.Errorf("failed to create university: %w", err)
	}
	return id, nil
}

func (r *UniversityRepository) GetUniversityByID(ctx context.Context, id string) (*domain.University, error) {
	var university domain.University
	query := `SELECT ` + universityColumns + ` FROM universities WHERE id = $1`
	err := r.db.GetContext(ctx, &university, query, id)
	if err != nil {
		if err == sql.ErrNoRows {
			return nil, nil
		}
		return nil, fmt.Errorf("failed to get university by id: %w", err)
	}
	return &university, nil
}

func (r *UniversityRepository) GetUniversityByName(ctx context.Context, name string) (*domain.University, error) {
	var university domain.University
	query := `SELECT ` + universityColumns + ` FROM universities WHERE name = $1`
	err := r.db.GetContext(ctx, &university, query, name)
	if err != nil {
		if err == sql.ErrNoRows {
			return nil, nil
		}
		return nil, fmt.Errorf("failed to get university by name: %w", err)
	}
	return &university, nil
}

func (r *UniversityRepository) GetAllUniversities(ctx context.Context) ([]domain.University, error) {
	var universities []domain.University
	query := `SELECT ` + universityColumns + ` FROM universities WHERE is_active=TRUE ORDER BY name`
	err := r.db.SelectContext(ctx, &universities, query)
	if err != nil {
		return nil, fmt.Errorf("failed to get all universities: %w", err)
	}
	return universities, nil
}

func (r *UniversityRepository) UpdateUniversity(ctx context.Context, id string, name string, fullName string, scheduleURL string, isActive bool) error {
	updatedAt := time.Now()
	query := `UPDATE universities SET name = $1, full_name = $2, schedule_url = $3, is_active = $4, updated_at = $5 WHERE id = $6`
	_, err := r.db.ExecContext(ctx, query, name, fullName, scheduleURL, isActive, updatedAt, id)
	if err != nil {
		return fmt.Errorf("failed to update university: %w", err)
	}
	return nil
}

func (r *UniversityRepository) DeleteUniversity(ctx context.Context, id string) error {
	query := `DELETE FROM universities WHERE id = $1`
	_, err := r.db.ExecContext(ctx, query, id)
	if err != nil {
		return fmt.Errorf("failed to delete university: %w", err)
	}
	return nil
}

func (r *UniversityRepository) GetSourceFreshness(ctx context.Context, universityID string) (*domain.SourceFreshness, error) {
	var freshness domain.SourceFreshness
	err := r.db.GetContext(ctx, &freshness, `
		SELECT COALESCE(u.schedule_url, '') AS schedule_url,
			snapshot.published_at AS last_success_at,
 scheduler_source_freshness_state(NOW(),COALESCE(ds.is_enabled,FALSE),ds.last_error,snapshot.published_at,COALESCE(ds.update_interval,3600)) AS state
		FROM universities u
		LEFT JOIN data_sources ds ON ds.university_id=u.id AND ds.lifecycle_status='active'
 LEFT JOIN parser_snapshots snapshot ON snapshot.id=ds.current_snapshot_id
 WHERE u.id=$1`, universityID)
	if err != nil {
		if err == sql.ErrNoRows {
			return nil, nil
		}
		return nil, fmt.Errorf("get source freshness for university %s: %w", universityID, err)
	}
	return &freshness, nil
}
