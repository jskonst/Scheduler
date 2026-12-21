package maxbot

import (
	"crypto/subtle"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
)

type sender struct {
	ID  int64 `json:"user_id"`
	Bot bool  `json:"is_bot"`
}

type update struct {
	Type      string `json:"update_type"`
	Timestamp int64  `json:"timestamp"`
	User      sender `json:"user"`
	Message   struct {
		Sender    sender `json:"sender"`
		Recipient struct {
			Type string `json:"chat_type"`
		} `json:"recipient"`
		Body struct {
			Text string `json:"text"`
			MID  string `json:"mid"`
		} `json:"body"`
	} `json:"message"`
}

func (u update) event() (string, int64, string) {
	m := u.Message
	switch {
	case u.Type == "bot_started" && u.User.ID > 0 && !u.User.Bot && u.Timestamp > 0:
		return fmt.Sprintf("start:%d:%d", u.User.ID, u.Timestamp), u.User.ID, "/start"
	case u.Type == "message_created" && m.Sender.ID > 0 && !m.Sender.Bot && m.Recipient.Type == "dialog" && m.Body.MID != "" && len(m.Body.MID) <= 256 && strings.TrimSpace(m.Body.Text) != "":
		return fmt.Sprintf("message:%d:%s", m.Sender.ID, m.Body.MID), m.Sender.ID, strings.TrimSpace(m.Body.Text)
	}
	return "", 0, ""
}

func (b *Bot) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if subtle.ConstantTimeCompare([]byte(b.secret), []byte(r.Header.Get("X-Max-Bot-Api-Secret"))) != 1 {
		w.WriteHeader(http.StatusForbidden)
		return
	}
	var u update
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
	if err != nil || json.Unmarshal(data, &u) != nil {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	id, user, input := u.event()
	if id != "" {
		_, err = b.scope.DB.ExecContext(r.Context(), `INSERT INTO max_inbox(id,user_id,payload)
 SELECT $1,$2,$3 FROM messenger_settings WHERE channel='max' AND enabled ON CONFLICT DO NOTHING`, id, user, input)
		if err != nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
	}
	w.WriteHeader(http.StatusOK)
}
