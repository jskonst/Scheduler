package maxbot

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
)

func (b *Bot) sendFile(ctx context.Context, user int64, file assistant.File) error {
	var info struct{ URL string }
	req, err := http.NewRequestWithContext(ctx, "POST", b.endpoint+"/uploads?type=file", nil)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", b.token)
	if err = b.uploadRequest(req, &info); err != nil {
		return err
	}
	u, err := url.Parse(info.URL)
	if err != nil || u.Scheme != "https" || u.User != nil || !strings.HasSuffix(u.Hostname(), ".max.ru") {
		return errors.New("invalid upload destination")
	}
	var buf bytes.Buffer
	writer := multipart.NewWriter(&buf)
	part, err := writer.CreateFormFile("data", file.Name)
	if err != nil {
		return err
	}
	if _, err = part.Write(file.Data); err != nil {
		return err
	}
	if err = writer.Close(); err != nil {
		return err
	}
	req, err = http.NewRequestWithContext(ctx, "POST", u.String(), &buf)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", writer.FormDataContentType())
	var media struct{ Token string }
	if err = b.uploadRequest(req, &media); err != nil {
		return err
	}
	if media.Token == "" {
		return errors.New("empty file token")
	}
	for attempt := 0; attempt < 4; attempt++ {
		_, err = b.post(ctx, fmt.Sprintf("/messages?user_id=%d", user), map[string]any{"attachments": []any{map[string]any{"type": "file", "payload": map[string]string{"token": media.Token}}}})
		if !errors.Is(err, errProcessing) || attempt == 3 {
			return err
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(time.Second << attempt):
		}
	}
	return err
}

var errProcessing = errors.New("attachment processing")

func (b *Bot) uploadRequest(req *http.Request, target any) error {
	res, err := b.client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return fmt.Errorf("upload status %d", res.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(target)
}
