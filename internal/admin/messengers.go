package admin

import (
	"errors"
	"net/http"

	"github.com/J0es1ick/Scheduler/internal/messenger"
)

func (s *Server) handleMessengers(w http.ResponseWriter, r *http.Request) {
	var items []messenger.Settings
	for _, channel := range []string{messenger.Telegram, messenger.Max} {
		item, err := (messenger.Scope{DB: s.store.db, Channel: channel}).Read(r.Context())
		if err != nil {
			writeAPIError(w, 500, "Не удалось загрузить настройки")
			return
		}
		items = append(items, item)
	}
	writeJSON(w, 200, map[string]any{"items": items, "max_configured": s.maxBot != nil, "webhook_url": s.maxBot.URL()})
}

func (s *Server) handleSaveMessenger(w http.ResponseWriter, r *http.Request) {
	var item messenger.Settings
	if decodeJSON(w, r, &item) != nil || item.Channel != r.PathValue("channel") || item.Validate() != nil {
		writeAPIError(w, 400, "Проверьте параметры бота и выбор вузов")
		return
	}
	if item.Channel == messenger.Max && item.Enabled && s.maxBot == nil {
		writeAPIError(w, 409, "Сначала настройте подключение MAX на сервере")
		return
	}
	saved, err := messenger.Save(r.Context(), s.store.db, item)
	switch {
	case errors.Is(err, messenger.ErrConflict):
		writeAPIError(w, 409, "Настройки уже изменились. Обновите страницу.")
	case errors.Is(err, messenger.ErrInvalid):
		writeAPIError(w, 400, "Проверьте выбранные вузы")
	case err != nil:
		writeAPIError(w, 500, "Не удалось сохранить настройки")
	default:
		s.writeAudit(r.Context(), identityFromContext(r.Context()), "messenger_update", "messenger", item.Channel, saved, s.requestIP(r))
		writeJSON(w, 200, saved)
	}
}

func (s *Server) handleMaxWebhook(w http.ResponseWriter, r *http.Request) {
	if s.maxBot == nil {
		writeAPIError(w, 409, "Подключение MAX ещё не настроено")
		return
	}
	if err := s.maxBot.Register(r.Context()); err != nil {
		writeAPIError(w, 502, "MAX не подтвердил подключение. Проверьте адрес и токен.")
		return
	}
	s.writeAudit(r.Context(), identityFromContext(r.Context()), "messenger_webhook", "messenger", "max", map[string]any{}, s.requestIP(r))
	writeJSON(w, 200, map[string]bool{"ok": true})
}
