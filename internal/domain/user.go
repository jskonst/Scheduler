package domain

import (
	"encoding/json"
	"time"
)

type User struct {
	DailyDayOffset                  int        `db:"daily_day_offset" json:"daily_day_offset"`
	DailyWeekdays                   int        `db:"daily_weekdays" json:"daily_weekdays"`
	DailySkipEmpty                  bool       `db:"daily_skip_empty" json:"daily_skip_empty"`
	NotificationsPausedUntil        *time.Time `db:"notifications_paused_until" json:"notifications_paused_until"`
	ServiceUpdatesConsent           *bool      `db:"service_updates_consent" json:"service_updates_consent"`
	ServiceUpdatesAnsweredAt        *time.Time `db:"service_updates_answered_at" json:"service_updates_answered_at"`
	ServiceUpdatesPromptKey         string     `db:"service_updates_prompt_key" json:"-"`
	ServiceUpdatesPromptDeliveredAt *time.Time `db:"service_updates_prompt_delivered_at" json:"service_updates_prompt_delivered_at"`
	ServiceUpdatesBackfill          bool       `db:"service_updates_backfill" json:"-"`
	UserRestrictions
	Role                 UserRole           `db:"role" json:"role"`
	TeacherID            string             `db:"teacher_id" json:"teacher_id"`
	TeacherScheduleView  ScheduleViewFormat `db:"teacher_schedule_view_format" json:"teacher_schedule_view_format"`
	DailyEnabled         bool               `db:"daily_enabled" json:"daily_enabled"`
	DailyTime            string             `db:"daily_time" json:"daily_time"`
	DailySetup           string             `db:"daily_setup" json:"daily_setup"`
	DailyNextAt          *time.Time         `db:"daily_next_at" json:"daily_next_at"`
	ID                   string             `db:"id" json:"id"`
	Username             string             `db:"username" json:"username"`
	IsAdmin              bool               `db:"is_admin" json:"is_admin"`
	DefaultGroupID       string             `db:"default_group_id" json:"default_group_id"`
	NotificationsEnabled bool               `db:"notifications_enabled" json:"notifications_enabled"`
	ReminderEnabled      bool               `db:"reminder_enabled" json:"reminder_enabled"`
	ReminderMinutes      int                `db:"reminder_minutes" json:"reminder_minutes"`
	QuietHoursEnabled    bool               `db:"quiet_hours_enabled" json:"quiet_hours_enabled"`
	QuietHoursStart      string             `db:"quiet_hours_start" json:"quiet_hours_start"`
	QuietHoursEnd        string             `db:"quiet_hours_end" json:"quiet_hours_end"`
	SearchScheduleView   ScheduleViewFormat `db:"search_schedule_view_format" json:"search_schedule_view_format"`
	CreatedAt            time.Time          `db:"created_at" json:"created_at"`
	UpdatedAt            time.Time          `db:"updated_at" json:"updated_at"`
}

type PersonalAppSession struct {
	Name      string    `db:"name" json:"name"`
	ExpiresAt time.Time `db:"expires_at" json:"expires_at"`
	CreatedAt time.Time `db:"created_at" json:"created_at"`
}

type UserDataExport struct {
	SchedulerID      string                  `json:"scheduler_id"`
	TrainingConsent  bool                    `json:"training_consent"`
	MaxID            string                  `json:"max_id,omitempty"`
	MaxDaily         string                  `json:"max_daily,omitempty"`
	MaxReminder      int                     `json:"max_reminder,omitempty"`
	Notes            []PersonalNote          `json:"personal_notes"`
	PersonalSessions []PersonalAppSession    `json:"personal_sessions"`
	PersonalChanges  []PersonalOverride      `json:"personal_schedule_changes"`
	Teacher          *Teacher                `json:"teacher,omitempty"`
	ExportedAt       time.Time               `json:"exported_at"`
	User             User                    `json:"user"`
	Subscriptions    []Subscription          `json:"subscriptions"`
	SupportRequests  []SupportRequest        `json:"support_requests"`
	AuditRecords     []PersonalAuditRecord   `json:"audit_records"`
	AdminSessions    []PersonalAdminSession  `json:"admin_sessions"`
	References       []PersonalDataReference `json:"references"`
}

type PersonalAuditRecord struct {
	ID         string          `db:"id" json:"id"`
	ActorName  string          `db:"actor_name" json:"actor_name"`
	Action     string          `db:"action" json:"action"`
	ObjectType string          `db:"object_type" json:"object_type"`
	ObjectID   string          `db:"object_id" json:"object_id"`
	Details    json.RawMessage `db:"details" json:"details"`
	IPAddress  string          `db:"ip_address" json:"ip_address"`
	CreatedAt  time.Time       `db:"created_at" json:"created_at"`
}

type PersonalAdminSession struct {
	Name       string    `db:"name" json:"name"`
	AuthMethod string    `db:"auth_method" json:"auth_method"`
	AdminRole  string    `db:"admin_role" json:"admin_role"`
	ExpiresAt  time.Time `db:"expires_at" json:"expires_at"`
	CreatedAt  time.Time `db:"created_at" json:"created_at"`
	LastSeenAt time.Time `db:"last_seen_at" json:"last_seen_at"`
}

type PersonalDataReference struct {
	Category     string    `db:"category" json:"category"`
	ObjectID     string    `db:"object_id" json:"object_id,omitempty"`
	Relationship string    `db:"relationship" json:"relationship"`
	CreatedAt    time.Time `db:"created_at" json:"created_at"`
}
