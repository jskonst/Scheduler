package assistant

import "context"

const DisabledMessage = "Scheduler AI сейчас выключен. Расписание и ручное редактирование остаются доступны."

func (e *Engine) Enabled(ctx context.Context, surface string) bool {
	if e == nil || e.DB == nil {
		return false
	}
	var enabled bool
	err := e.DB.GetContext(ctx, &enabled, `SELECT enabled AND CASE $1::text
		WHEN 'telegram' THEN telegram_enabled WHEN 'max' THEN max_enabled WHEN 'mini' THEN mini_enabled
		ELSE FALSE END FROM ai_settings`, surface)
	return err == nil && enabled
}
