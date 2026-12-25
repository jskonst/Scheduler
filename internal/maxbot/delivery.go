package maxbot

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/service"
)

type recipient struct {
	MaxID                                      int64 `db:"max_id"`
	Owner, Target, University, Timezone, Daily string
	Minutes                                    int
	Since                                      time.Time
}

func (b *Bot) deliver(ctx context.Context) {
	ticker := time.NewTicker(time.Minute)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case now := <-ticker.C:
			_ = b.tick(ctx, now)
		}
	}
}

const recipients = `SELECT a.max_id,a.owner_id AS owner,CASE WHEN u.role='teacher' THEN u.teacher_id ELSE u.default_group_id END AS target,
 un.id AS university,un.timezone,coalesce(to_char(s.daily_time,'HH24:MI'),'') AS daily,coalesce(s.reminder_minutes,0) AS minutes,greatest(s.since_at,m.updated_at) AS since
 FROM max_delivery_settings s JOIN scheduler_accounts a ON a.max_id=s.max_id JOIN users u ON u.id=a.owner_id
 LEFT JOIN groups g ON g.id=u.default_group_id AND g.is_active LEFT JOIN teachers t ON t.id=u.teacher_id
 JOIN universities un ON un.id=CASE WHEN u.role='teacher' THEN t.university_id ELSE g.university_id END
 JOIN messenger_catalog c ON c.channel='max' AND c.university_id=un.id JOIN messenger_settings m ON m.channel=c.channel
 WHERE m.enabled AND un.is_active AND NOT u.bot_blocked AND (s.daily_time IS NOT NULL OR s.reminder_minutes IS NOT NULL)`

func (b *Bot) tick(ctx context.Context, now time.Time) error {
	var rows []recipient
	if err := b.scope.DB.SelectContext(ctx, &rows, recipients); err != nil {
		return err
	}
	db := b.scope.DB
	s := service.NewScheduleService(repository.NewLessonRepository(db), repository.NewSemesterRepository(db), repository.NewGroupRepository(db))
	s.Scope = b.scope
	for _, r := range rows {
		loc, err := time.LoadLocation(r.Timezone)
		if err != nil {
			continue
		}
		day := now.In(loc)
		at := func(d, clock string) time.Time {
			v, _ := time.ParseInLocation("2006-01-02 15:04", d+" "+clock, loc)
			return v
		}
		today := day.Format(time.DateOnly)
		daily := at(today, r.Daily)
		due := r.Daily != "" && !now.Before(daily) && daily.After(r.Since)
		if !due && r.Minutes == 0 {
			continue
		}
		agenda, err := s.PersonalAgenda(ctx, r.Owner, r.Target, day, day.AddDate(0, 0, 1))
		if err != nil {
			continue
		}
		for _, d := range agenda.Days {
			text := agenda.Target.UniversityName + " · " + agenda.Target.Name + " · " + d.Date
			n := 0
			for _, item := range d.Lessons {
				if item.Cancelled {
					continue
				}
				n++
				l := item.Lesson
				who := l.Teacher
				if agenda.Target.Role == domain.RoleTeacher {
					who = l.GroupName
				}
				line := fmt.Sprintf("%.5s–%.5s · %s · %s · %s", l.TimeStart, l.TimeEnd, l.Subject, l.Room, who)
				text += "\n" + line
				start := at(d.Date, l.TimeStart[:min(5, len(l.TimeStart))])
				send := start.Add(-time.Duration(r.Minutes) * time.Minute)
				if r.Minutes > 0 && send.After(r.Since) && !now.Before(send) && now.Before(start) {
					if err = b.dispatch(ctx, r, now, start, "lesson:"+d.Date+":"+r.Target+":"+l.ID, "Скоро занятие\n"+line); err != nil {
						return err
					}
				}
			}
			if due && d.Date == today {
				if n == 0 {
					text += "\nСегодня занятий нет."
				}
				if agenda.Freshness != nil && strings.Contains(agenda.Freshness.State, "unavailable") {
					text = "Публикация расписания временно недоступна."
				}
				if err = b.dispatch(ctx, r, now, at(today, "00:00").AddDate(0, 0, 1), "daily:"+today, text); err != nil {
					return err
				}
			}
		}
	}
	return nil
}

func (b *Bot) dispatch(ctx context.Context, r recipient, now, expires time.Time, job, text string) error {
	db := b.scope.DB
	var progress int
	rows, err := db.QueryxContext(ctx, `INSERT INTO max_deliveries(max_id,job,attempts,next_at,expires_at) VALUES($1,$2,1,$3::timestamptz+interval '90 seconds',$4) ON CONFLICT(max_id,job) DO UPDATE SET attempts=max_deliveries.attempts+1,next_at=EXCLUDED.next_at WHERE max_deliveries.next_at<=$3 AND max_deliveries.attempts<6 AND max_deliveries.expires_at>$3 RETURNING progress`, r.MaxID, job, now, expires)
	if err != nil {
		return err
	}
	if !rows.Next() {
		rows.Close()
		return rows.Err()
	}
	err = rows.Scan(&progress)
	rows.Close()
	if err != nil {
		return err
	}
	parts := assistant.Parts(text)
	for i := progress; i < len(parts); i++ {
		var check recipient
		if err = db.GetContext(ctx, &check, recipients+" AND a.max_id=$1", r.MaxID); err != nil || check != r {
			return nil
		}
		status, sendErr := b.post(ctx, fmt.Sprintf("/messages?user_id=%d", r.MaxID), map[string]string{"text": parts[i]})
		if sendErr != nil {
			if status >= 400 && status < 500 && status != 429 {
				_, err = db.ExecContext(ctx, "UPDATE max_deliveries SET next_at=NULL WHERE max_id=$1 AND job=$2", r.MaxID, job)
			}
			return err
		}
		if _, err = db.ExecContext(ctx, "UPDATE max_deliveries SET progress=$3,next_at=CASE WHEN $4 THEN NULL ELSE next_at END WHERE max_id=$1 AND job=$2", r.MaxID, job, i+1, i == len(parts)-1); err != nil {
			return err
		}
	}
	return nil
}
