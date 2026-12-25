package maxbot

import (
	"context"
	"fmt"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

func (b *Bot) engine() *assistant.Engine {
	u, _ := url.Parse(b.webhook)
	return &assistant.Engine{DB: b.scope.DB, Parser: b.Assistant, PublicURL: u.Scheme + "://" + u.Host}
}

func (b *Bot) interact(ctx context.Context, id string, user int64, state *profile, input string) (string, error) {
	engine := b.engine()
	owner, err := engine.EnsureMax(ctx, user)
	if err != nil {
		return "", err
	}
	uid := strconv.FormatInt(user, 10)
	if input == "/reset" || input == "/account" {
		link, err := engine.AccessURL(ctx, "max", uid)
		if err != nil {
			return "", err
		}
		return "Аккаунт Scheduler. Можно отключить мессенджер, восстановить доступ или удалить аккаунт. Личная ссылка на 10 минут, не пересылайте её.\n" + link, nil
	}
	if input == "/cancel" {
		*state = profile{}
		input = "/start"
	}
	u, err := repository.NewUserRepository(b.scope.DB).GetUserByID(ctx, owner)
	if err != nil {
		return "", err
	}
	if u == nil || u.BotBlocked {
		return "Доступ ограничен.", nil
	}
	ready := false
	var university string
	err = b.scope.DB.GetContext(ctx, &university, `SELECT COALESCE(CASE WHEN u.role='teacher' THEN t.university_id ELSE g.university_id END,'') FROM users u LEFT JOIN groups g ON g.id=u.default_group_id LEFT JOIN teachers t ON t.id=u.teacher_id WHERE u.id=$1`, owner)
	if err != nil {
		return "", err
	}
	if university != "" {
		ready = true
	}
	if state.Stage == "ready" && !ready {
		if err = b.bind(ctx, owner, *state); err != nil {
			return "", err
		}
		ready = true
	}
	selecting := state.Stage != "" && state.Stage != "ready"
	if selecting && (input == "да" || input == "Подтвердить" || input == "нет" || input == "Отмена") {
		var pending bool
		if err = b.scope.DB.GetContext(ctx, &pending, "SELECT EXISTS(SELECT 1 FROM ai_pending p JOIN scheduler_accounts a ON p.account_id=a.id WHERE a.max_id=$1 AND p.surface='max' AND p.expires_at>now())", user); err != nil {
			return "", err
		}
		if pending {
			selecting = false
		}
	}
	if ready && input == "/start" {
		*state = profile{Stage: "ready"}
		input = "/today"
		selecting = false
	}
	if input == "/change" || selecting && input != "/start" && !(state.Stage == "university" && len(strings.Fields(input)) >= 2) || !ready && input == "/start" {
		oldStage := state.Stage
		reply, err := b.reply(ctx, state, input)
		if err != nil {
			return "", err
		}
		if state.Stage == "ready" && oldStage == "choice" {
			if err = b.bind(ctx, owner, *state); err != nil {
				return "", err
			}
			input = "/today"
		} else {
			if state.Stage == "university" && engine.Enabled(ctx, "max") {
				reply += "\nМожно также написать роль, вуз и группу или ФИО. Доступ и восстановление — /account. Отмена — /cancel."
			}
			return reply, nil
		}
	}
	if len([]rune(input)) > 1024 {
		return "Сократите запрос до 1024 символов.", nil
	}
	result, err := engine.Talk(ctx, assistant.Input{User: uid, Surface: "max", ID: fmt.Sprintf("%x", []byte(id))[:min(len(id)*2, 128)], Text: input})
	if err != nil {
		return "", err
	}
	if !ready && len(result.Choices) > 0 && state.Stage == "university" {
		*state = profile{}
	}
	if len(result.Changed) > 0 && (ready || slices.Contains(result.Changed, "profile")) {
		*state = profile{Stage: "ready"}
	}
	if len(result.Files) > 0 {
		upload, cancel := context.WithTimeout(ctx, 14*time.Second)
		defer cancel()
		for i, file := range result.Files {
			if err = b.sendFile(upload, user, file); err != nil {
				link, fallbackErr := engine.DownloadURL(ctx, uid, result.University, result.Files[i:])
				if fallbackErr != nil {
					return "Не удалось передать файл в MAX. Попробуйте ещё раз.", nil
				}
				return "Вложение недоступно в MAX. Скачайте оставшиеся файлы по личной ссылке в течение 10 минут. Никому её не пересылайте.\n" + link, nil
			}
		}
	}
	if result.Text == "" {
		return "Попробуйте /today, /tomorrow, /week или /change.", nil
	}
	if len(result.Choices) > 0 && result.Ticket == "" && !strings.Contains(result.Text, "\n1. ") {
		result.Text += "\n\n" + strings.Join(result.Choices, "\n")
	}
	return result.Text, nil
}

func (b *Bot) bind(ctx context.Context, owner string, p profile) error {
	tx, err := b.scope.DB.BeginTxx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var ok bool
	if err = tx.GetContext(ctx, &ok, `SELECT EXISTS(SELECT 1 FROM messenger_catalog WHERE channel='max' AND university_id=$1)`, p.University); err != nil {
		return err
	}
	if !ok {
		return repository.ErrPersonalConflict
	}
	if p.Role == string(domain.RoleStudent) {
		if err = tx.GetContext(ctx, &ok, `SELECT is_active AND university_id=$2 FROM groups WHERE id=$1`, p.Target.ID, p.University); err != nil || !ok {
			return repository.ErrPersonalConflict
		}
		if _, err = tx.ExecContext(ctx, `INSERT INTO subscriptions(id,user_id,object_type,object_id) VALUES(gen_random_uuid()::text,$1,'group',$2) ON CONFLICT DO NOTHING`, owner, p.Target.ID); err != nil {
			return err
		}
		_, err = tx.ExecContext(ctx, `UPDATE users SET role='student',default_group_id=$2,updated_at=now() WHERE id=$1`, owner, p.Target.ID)
	} else {
		var teacher string
		if err = tx.GetContext(ctx, &teacher, `INSERT INTO teachers(id,university_id,name,name_key) VALUES(gen_random_uuid()::text,$1,$2,$3) ON CONFLICT(university_id,name_key) DO UPDATE SET name=EXCLUDED.name RETURNING id`, p.University, p.Target.Name, searchtext.TokenKey(p.Target.Name)); err != nil {
			return err
		}
		_, err = tx.ExecContext(ctx, `UPDATE users SET role='teacher',teacher_id=$2,updated_at=now() WHERE id=$1`, owner, teacher)
	}
	if err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, "DELETE FROM ai_dialogs WHERE account_id=(SELECT id FROM scheduler_accounts WHERE owner_id=$1)", owner); err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, "DELETE FROM ai_pending WHERE account_id=(SELECT id FROM scheduler_accounts WHERE owner_id=$1)", owner); err != nil {
		return err
	}
	return tx.Commit()
}
