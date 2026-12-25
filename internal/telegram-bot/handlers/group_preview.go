package handlers

import (
	"context"
	"fmt"
	"html"
	"log/slog"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/dto"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/keyboards"
	tele "gopkg.in/telebot.v3"
)

func (h *Handler) showGroupSearch(ctx context.Context, c tele.Context, state *dto.UserState, input string, day *assistant.DayQuery) error {
	back := h.mainMenu(c)
	if day == nil {
		back = keyboards.CancelButton(state.FlowNonce)
	}
	universities, err := h.UniversityService.GetAll(ctx)
	if err != nil {
		return c.Send("Не удалось загрузить вузы.", back)
	}
	university, query, err := resolveGroupInput(input, state.UniversityID, false, universities)
	if err != nil {
		return c.Send(err.Error(), back)
	}
	group, groups, err := catalog.LookupGroup(ctx, h.GroupService, university.ID, query)
	if err != nil {
		slog.Error("find group failed", "err", err)
		return c.Send("Не удалось выполнить поиск. Попробуйте позже.", back)
	}
	if group == nil {
		return c.Send(qualifiedGroupSuggestionsText(university.Name, groups), back)
	}
	target := &scheduleTarget{
		UserID:  fmt.Sprint(c.Sender().ID),
		GroupID: group.ID, GroupName: group.Name, UniversityID: university.ID, University: university.Name,
		ViewFormat: domain.ScheduleViewVisual, Public: true,
	}

	if day != nil {
		target.ViewFormat = domain.ScheduleViewCompact
	}
	if state.Role == domain.RoleStudent {
		subscriptions, err := h.SubscriptionService.GetGroupSubscriptions(ctx, target.UserID)
		if err != nil {
			return c.Send("Не удалось загрузить настройки расписания.", back)
		}
		for _, sub := range subscriptions {
			if sub.GroupID == group.ID {
				target.ViewFormat, target.Subgroup, target.Public = sub.ScheduleViewFormat, sub.Subgroup, false
				break
			}
		}
	}
	state.Step = "done"
	state.FlowNonce = ""
	state.GroupPreview = dto.GroupPreview{}
	if day == nil {
		h.StateManager.Set(c.Sender().ID, state)
		return h.sendTargetWeek(ctx, c, target, h.targetNow(ctx, target), 7)
	}
	now := h.targetNow(ctx, target)
	date := dateAtLocation(now, now.Location()).AddDate(0, 0, day.Offset)
	if day.Question.Specific() {
		h.StateManager.Set(c.Sender().ID, state)
		return h.sendQuestion(ctx, c, target, date, day.Question, state.LastDay)
	}
	days, err := h.getScheduleForTarget(ctx, target, date, date)
	if err != nil {
		return sendScheduleLoadError(c, err)
	}
	if len(days) == 0 {
		days = []dto.DaySchedule{{Date: date}}
	}
	menu := &tele.ReplyMarkup{}
	menu.Inline(menu.Row(menu.Data("Подробнее", "schedule_date", date.Format("2006-01-02"), target.navigationReference())))
	if state.Role == domain.RoleStudent && state.GroupID != group.ID {
		state.GroupPreview = dto.GroupPreview{GroupID: group.ID, UniversityID: university.ID, Name: group.Name, CanSubscribe: target.Public}
		state.FlowNonce = newFlowNonce()
		actions := &tele.ReplyMarkup{}
		row := actions.Row()
		if target.Public {
			row = append(row, actions.Data("Подписаться", "quick_group", "subscribe", state.FlowNonce))
		}
		row = append(row, actions.Data("Сделать основной", "quick_group", "primary", state.FlowNonce))
		actions.Inline(row)
		menu.InlineKeyboard = append(actions.InlineKeyboard, menu.InlineKeyboard...)
	}
	h.StateManager.Set(c.Sender().ID, state)
	header := "<b>" + html.EscapeString(university.Name+" · "+group.Name) + "</b>"
	if err = h.sendScheduleView(ctx, c, days, target, date, 1, menu, header); err != nil {
		return err
	}
	h.rememberAnswer(c, target, assistant.Answer{Date: date}, assistant.Question{}, state.LastDay)
	return nil
}

func (h *Handler) rememberAnswer(c tele.Context, target *scheduleTarget, answer assistant.Answer, question assistant.Question, previous assistant.DayMemory) {
	if h.Assistant == nil || isGroupChat(c) {
		return
	}
	id := c.Sender().ID
	state := h.StateManager.Get(id)
	if state == nil || state.Step != "done" || state.UniversityID != target.UniversityID {
		return
	}
	group := ""
	if target.GroupID != "" && target.GroupID != state.GroupID {
		group = target.GroupName
	} else if target.TeacherName != state.TeacherName {
		return
	}
	now := time.Now().In(answer.Date.Location())
	state.LastDay = previous.Continue(answer, group, question, now).Observe(c.Text(), now)
	h.StateManager.Set(id, state)
}

func (h *Handler) HandleQuickGroup(c tele.Context) error {
	id := c.Sender().ID
	state := h.StateManager.Get(id)
	args := callbackArguments(c)
	if len(args) != 2 || !validFlow(state, "done", args[1]) || state.Role != domain.RoleStudent || state.GroupPreview.GroupID == "" {
		return respondStaleCallback(c)
	}
	preview := state.GroupPreview
	action := args[0]
	if preview.Confirming {
		if action != "save" && action != "cancel" {
			return respondStaleCallback(c)
		}
	} else if action != "primary" && !(action == "subscribe" && preview.CanSubscribe) {
		return respondStaleCallback(c)
	}
	_ = c.Respond()
	state.GroupPreview = dto.GroupPreview{}
	state.FlowNonce = ""
	h.StateManager.Set(id, state)
	if action == "cancel" {
		return editOrSend(c, "Основная группа осталась прежней.", h.mainMenu(c))
	}
	ctx, cancel := reqCtx()
	defer cancel()
	current, err := h.readyState(ctx, id)
	if err != nil {
		return c.Send("Не удалось проверить профиль. Повторите поиск позже.")
	}
	if current == nil || current.Role != domain.RoleStudent || current.GroupID != state.GroupID {
		return c.Send("Профиль изменился. Откройте расписание группы ещё раз.")
	}
	group, err := h.GroupService.GetGroupByName(ctx, preview.UniversityID, preview.Name)
	if err != nil {
		return c.Send("Не удалось проверить группу. Повторите поиск позже.")
	}
	if group == nil || !group.IsActive || group.ID != preview.GroupID || group.UniversityID != preview.UniversityID {
		return c.Send("Группа больше недоступна. Повторите поиск.")
	}
	university, err := h.UniversityService.GetByID(ctx, group.UniversityID)
	if err != nil || university == nil || !university.IsActive {
		return c.Send("Вуз сейчас недоступен. Повторите поиск позже.")
	}
	name := university.Name + " · " + group.Name
	switch action {
	case "primary":
		preview.Confirming = true
		current.GroupPreview = preview
		current.FlowNonce = newFlowNonce()
		h.StateManager.Set(id, current)
		menu := &tele.ReplyMarkup{}
		menu.Inline(menu.Row(menu.Data("Подтвердить", "quick_group", "save", current.FlowNonce), menu.Data("Отмена", "quick_group", "cancel", current.FlowNonce)))
		return c.Send(fmt.Sprintf("Сменить основную группу?\nСейчас — %s · %s\nПосле смены — %s", current.University, current.Query, name), menu)
	case "subscribe":
		if err = h.SubscriptionService.Subscribe(ctx, fmt.Sprint(id), group.ID, "group"); err != nil {
			return c.Send("Не удалось оформить подписку. Повторите поиск позже.")
		}
		return c.Send("Подписка добавлена. "+name, h.mainMenu(c))
	case "save":
		if err = h.SubscriptionService.SubscribeAndSetDefault(ctx, fmt.Sprint(id), group.ID); err != nil {
			return c.Send("Не удалось сменить основную группу. Повторите поиск позже.")
		}
		if _, _, err = h.restoreProfile(ctx, id); err != nil {
			return c.Send("Группа сохранена. Откройте /start для обновления профиля.")
		}
		return editOrSend(c, "Основная группа изменена. "+name, h.mainMenu(c))
	}
	return respondStaleCallback(c)
}
