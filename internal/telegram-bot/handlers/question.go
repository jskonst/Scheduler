package handlers

import (
	"context"
	"html"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	tele "gopkg.in/telebot.v3"
)

func (h *Handler) sendQuestion(ctx context.Context, c tele.Context, target *scheduleTarget, date time.Time, question assistant.Question, previous assistant.DayMemory) error {
	if question.Subject != "" {
		catalog, ok := h.ScheduleService.(interface {
			DisciplineNames(context.Context, string) ([]string, error)
		})
		if !ok {
			return c.Send("Каталог дисциплин недоступен.")
		}
		names, err := catalog.DisciplineNames(ctx, target.UniversityID)
		if err != nil {
			return sendScheduleLoadError(c, err)
		}
		text := ""
		if msg := c.Message(); msg != nil {
			text = msg.Text
		}
		q, prompt, err := assistant.CheckSubject(ctx, h.Assistant, "", text, question, names)
		if err != nil {
			return sendScheduleLoadError(c, err)
		}
		if prompt.Text != "" {
			return c.Send(prompt.Text)
		}
		question = q
	}
	days, err := h.getScheduleForTarget(ctx, target, date, question.Until(date))
	if err != nil {
		return sendScheduleLoadError(c, err)
	}
	schedule := make(map[time.Time][]domain.Lesson, len(days))
	for _, d := range days {
		schedule[helpers.NormalizeDate(d.Date)] = d.Lessons
	}
	answer := question.Answer(schedule, date, h.targetNow(ctx, target), target.showGroupNames())
	text := "<b>" + html.EscapeString(target.displayName()+" · "+answer.Date.Format("02.01.2006")) + "</b>\n" +
		html.EscapeString(answer.Text) + "\n" + h.sourceFreshnessText(target.UniversityID)
	menu := &tele.ReplyMarkup{}
	menu.Inline(menu.Row(menu.Data("Расписание на день", "schedule_date", answer.Date.Format(time.DateOnly), target.navigationReference())))
	if err := c.Send(text, menu, tele.ModeHTML); err != nil {
		return err
	}
	h.rememberAnswer(c, target, answer, question, previous)
	return nil
}
