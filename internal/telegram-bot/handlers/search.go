package handlers

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/dto"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/keyboards"
	tgbotapi "gopkg.in/telebot.v3"
)

func (h *Handler) HandleSearch(c tgbotapi.Context) error {
	ctx, cancel := reqCtx()
	defer cancel()
	state, err := h.readyState(ctx, c.Sender().ID)
	if err != nil {
		slog.Error("restore profile before search failed", "user_id", c.Sender().ID, "err", err)
		return c.Send("Не удалось загрузить профиль. Попробуйте ещё раз позже.")
	}
	if state == nil || state.Step != "done" {
		return c.Send("Сначала настройте профиль: /start")
	}
	if !state.GroupActive && state.Role != domain.RoleTeacher {
		return c.Send("Основная группа временно недоступна. Выберите другую группу в «Мои группы» и запустите поиск снова.", h.mainMenu(c))
	}
	state.Step = "choosing_search_type"
	state.SearchQuery = ""
	state.TeacherCandidates = nil
	state.TeacherSearchOrigin = ""
	state.FlowNonce = newFlowNonce()
	h.StateManager.Set(c.Sender().ID, state)
	return c.Send("Выберите критерий поиска:", keyboards.SearchTypeSelector(state.FlowNonce))
}

func (h *Handler) HandleCancelSearch(c tgbotapi.Context) error {
	userID := c.Sender().ID
	args := callbackArguments(c)
	current := h.StateManager.Get(userID)
	if len(args) < 1 || !validFlow(current, "awaiting_search_query", args[0]) {
		return respondStaleCallback(c)
	}
	ctx, cancel := reqCtx()
	defer cancel()
	state, _, err := h.restoreProfile(ctx, userID)
	if err != nil {
		return c.Send("Не удалось восстановить профиль. Попробуйте позже.")
	}
	if state == nil {
		return c.Send("Сначала настройте профиль: /start")
	}
	state.Step = "choosing_search_type"
	state.SearchQuery = ""
	state.FlowNonce = newFlowNonce()
	h.StateManager.Set(userID, state)
	_ = c.Respond()
	return editOrSend(c, "Выберите критерий поиска:", keyboards.SearchTypeSelector(state.FlowNonce))
}

func (h *Handler) HandleSearchResult(c tgbotapi.Context, state *dto.UserState) error {
	ctx, cancel := reqCtx()
	defer cancel()
	if state == nil {
		return c.Send("Поиск устарел. Откройте его снова.", h.mainMenu(c))
	}
	available, err := h.ensureActiveSearchContext(ctx, c.Sender().ID, state)
	if err != nil {
		slog.Error("refresh profile before search execution failed", "user_id", c.Sender().ID, "err", err)
		return c.Send("Не удалось проверить профиль. Попробуйте позже.", h.mainMenu(c))
	}
	if !available {
		return c.Send("Профиль изменился или расписание стало недоступно. Запустите поиск снова.", h.mainMenu(c))
	}

	now := time.Now().In(h.universityLocation(ctx, state.UniversityID))
	to := now.AddDate(0, 0, 6)

	var days []dto.DaySchedule
	showGroupNames := false

	switch state.SearchType {
	case dto.SearchTypeGroup:
		return h.showGroupSearch(ctx, c, state, state.SearchQuery, nil)

	case dto.SearchTypeTeacher:
		origin := state.TeacherSearchOrigin
		if origin == "" {
			origin = "search"
		}
		return h.beginTeacherSearch(ctx, c, state, state.SearchQuery, origin)

	case dto.SearchTypeRoom:
		showGroupNames = true
		data, err := h.ScheduleService.GetScheduleForRoomRange(ctx, state.UniversityID, state.SearchQuery, now, to)
		if err != nil {
			return c.Send("Ошибка получения расписания.")
		}
		days = mapToDaySchedule(data)

	case dto.SearchTypeDiscipline:
		var data map[time.Time][]domain.Lesson
		var err error
		if state.Role == domain.RoleTeacher {
			data, err = h.ScheduleService.GetScheduleForTeacherRange(ctx, state.UniversityID, state.TeacherName, now, to)
			showGroupNames = true
		} else {
			data, err = h.ScheduleService.GetScheduleForGroupRange(ctx, state.GroupID, now, to)
		}
		if err != nil {
			return c.Send("Ошибка получения расписания.")
		}
		if personal, ok := h.ScheduleService.(interface {
			PersonalizeSchedule(context.Context, string, string, string, string, map[time.Time][]domain.Lesson) (map[time.Time][]domain.Lesson, error)
		}); ok {
			teacher := ""
			if state.Role == domain.RoleTeacher {
				teacher = state.TeacherName
			}
			data, err = personal.PersonalizeSchedule(ctx, fmt.Sprint(c.Sender().ID), state.GroupID, state.UniversityID, teacher, data)
			if err != nil {
				return c.Send("Не удалось загрузить личное расписание.")
			}
		}
		subgroup := 0
		if h.SubscriptionService != nil && state.Role != domain.RoleTeacher {
			subscriptions, subscriptionErr := h.SubscriptionService.GetGroupSubscriptions(ctx, fmt.Sprint(c.Sender().ID))
			if subscriptionErr != nil {
				return c.Send("Не удалось загрузить настройки расписания.")
			}
			for _, subscription := range subscriptions {
				if subscription.GroupID == state.GroupID {
					subgroup = subscription.Subgroup
					break
				}
			}
		}
		days = disciplineSearchDays(data, state.SearchQuery, subgroup)
	}

	if len(days) == 0 {
		state.Step = "awaiting_search_query"
		h.StateManager.Set(c.Sender().ID, state)
		return c.Send(
			"По вашему запросу ничего не найдено.\nПопробуйте ввести снова или вернитесь назад:",
			keyboards.CancelButton(state.FlowNonce),
		)
	}

	state.Step = "done"
	h.StateManager.Set(c.Sender().ID, state)

	slog.Info("search completed", "type", state.SearchType, "days", len(days))

	header := fmt.Sprintf("Результаты поиска: %s", state.SearchQuery)
	if err := c.Send(header); err != nil {
		return err
	}
	if showGroupNames {
		return h.sendDaysWithGroupNames(c, days, state.UniversityID)
	}
	return h.sendDays(c, days, state.UniversityID)
}

func disciplineSearchDays(
	data map[time.Time][]domain.Lesson,
	query string,
	subgroup int,
) []dto.DaySchedule {
	filtered := make(map[time.Time][]domain.Lesson, len(data))
	for date, lessons := range data {
		for _, lesson := range lessons {
			if subgroup > 0 && lesson.Subgroup != 0 && lesson.Subgroup != subgroup {
				continue
			}
			if _, matches := searchtext.MatchDiscipline(lesson.Subject, query); matches {
				filtered[date] = append(filtered[date], lesson)
			}
		}
	}
	return mapToDaySchedule(filtered)
}

func (h *Handler) ensureActiveSearchContext(
	ctx context.Context,
	userID int64,
	current *dto.UserState,
) (bool, error) {
	fresh, _, err := h.restoreProfile(ctx, userID)
	if err != nil {
		return false, err
	}
	if fresh == nil {
		h.StateManager.Delete(userID)
		return false, nil
	}
	if (!fresh.GroupActive && fresh.Role != domain.RoleTeacher) || fresh.TeacherID != current.TeacherID || (current.Role != "" && fresh.Role != current.Role) || fresh.GroupID != current.GroupID || fresh.UniversityID != current.UniversityID {
		return false, nil
	}
	h.StateManager.Set(userID, current)
	return true, nil
}
