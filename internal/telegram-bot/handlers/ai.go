package handlers

import (
	"bytes"
	"fmt"
	"slices"
	"strings"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	tele "gopkg.in/telebot.v3"
)

func isAssistantControl(text string) bool {
	switch strings.ToLower(text) {
	case "помогать улучшать scheduler ai", "отключить обучение", "конфиденциальность", "начать заново", "подтвердить", "отмена":
		return true
	}
	return false
}

func (h *Handler) HandleAccount(c tele.Context) error {
	if h.AI == nil {
		return c.Send("Управление аккаунтом недоступно.")
	}
	ctx, cancel := reqCtx()
	defer cancel()
	id := fmt.Sprint(c.Sender().ID)
	if _, err := h.UserService.RegisterOrGetUser(ctx, id, c.Sender().Username); err != nil {
		return err
	}
	link, err := h.AI.AccessURL(ctx, "telegram", id)
	if err != nil {
		return c.Send("Не удалось открыть настройки аккаунта.")
	}
	return c.Send("Настройки аккаунта Scheduler. Личная ссылка действует 10 минут. Никому её не пересылайте.\n"+link, tele.NoPreview)
}

func (h *Handler) HandleAI(c tele.Context) error {
	if h.AI == nil {
		return c.Send("Scheduler AI сейчас недоступен.")
	}
	text := strings.TrimSpace(strings.TrimPrefix(c.Text(), "/ai"))
	if text == "" {
		text = "/ai"
	}
	sent, err := h.assistantMessage(c, text, "")
	if !sent && err == nil {
		ctx, cancel := reqCtx()
		defer cancel()
		if !h.AI.Enabled(ctx, "telegram") {
			return c.Send(assistant.DisabledMessage)
		}
		return c.Send("Уточните запрос или выберите действие в меню /start.")
	}
	return err
}

func (h *Handler) HandleAIAnswer(c tele.Context) error {
	if h.AI == nil || isGroupChat(c) {
		return nil
	}
	args := callbackArguments(c)
	if len(args) != 2 {
		return respondStaleCallback(c)
	}
	_ = c.Respond()
	_, err := h.assistantMessage(c, args[0], args[1])
	return err
}

func (h *Handler) assistantMessage(c tele.Context, text, ticket string) (bool, error) {
	ctx, cancel := reqCtx()
	defer cancel()
	id := fmt.Sprint(c.Sender().ID)
	var key string
	if c.Callback() != nil {
		key = "cb:" + c.Callback().ID
	} else if c.Message() != nil {
		key = fmt.Sprint(c.Message().ID)
	} else {
		return false, nil
	}
	r, err := h.AI.Talk(ctx, assistant.Input{ID: key, Text: text, Ticket: ticket, User: id, Surface: "telegram"})
	if err != nil {
		return true, c.Send("Не удалось обработать запрос. Проверьте профиль через /start.")
	}
	if r.Text == "" {
		return false, nil
	}
	opts := &tele.SendOptions{DisableWebPagePreview: true}
	if r.Ticket != "" {
		menu := &tele.ReplyMarkup{}
		menu.Inline(menu.Row(menu.Data("Подтвердить", "ai_answer", "да", r.Ticket), menu.Data("Отмена", "ai_answer", "нет", r.Ticket)))
		opts.ReplyMarkup = menu
	} else if len(r.Choices) > 0 {
		menu := &tele.ReplyMarkup{OneTimeKeyboard: true, ResizeKeyboard: true}
		var rows []tele.Row
		for _, choice := range r.Choices {
			rows = append(rows, menu.Row(menu.Text(choice)))
		}
		menu.Reply(rows...)
		opts.ReplyMarkup = menu
	}
	for _, part := range assistant.Parts(r.Text) {
		if err = c.Send(part, opts); err != nil {
			return true, err
		}
	}
	for _, file := range r.Files {
		doc := &tele.Document{File: tele.FromReader(bytes.NewReader(file.Data)), FileName: file.Name}
		if err = c.Send(doc); err != nil {
			return true, err
		}
	}
	if slices.Contains(r.Changed, "profile") {
		return true, h.finishProfileSetup(c)
	}
	return true, nil
}
