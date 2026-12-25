package maxbot

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/messenger"
	"github.com/jmoiron/sqlx"
)

const WebhookPath = "/api/max/webhook"

type Bot struct {
	Assistant                        assistant.Parser
	scope                            messenger.Scope
	client                           *http.Client
	endpoint, token, secret, webhook string
}

func New(db *sqlx.DB, token, secret, publicURL string) *Bot {
	u, err := url.Parse(strings.TrimSpace(publicURL))
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Port() != "" || u.RawQuery != "" || u.Fragment != "" || strings.TrimSpace(token) == "" || !regexp.MustCompile("^[a-zA-Z0-9_-]{5,256}$").MatchString(secret) {
		return nil
	}
	return &Bot{
		scope:    messenger.Scope{DB: db, Channel: messenger.Max},
		client:   &http.Client{Timeout: 7 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }},
		endpoint: "https://platform-api2.max.ru", token: strings.TrimSpace(token), secret: secret, webhook: u.JoinPath(WebhookPath).String(),
	}
}

func (b *Bot) URL() string {
	if b == nil {
		return ""
	}
	return b.webhook
}

func (b *Bot) AddTrustedCA(pem string) error {
	roots, err := x509.SystemCertPool()
	if err != nil {
		return err
	}
	if !roots.AppendCertsFromPEM([]byte(strings.ReplaceAll(pem, `\n`, "\n"))) {
		return errors.New("invalid MAX_CA_CERT_PEM")
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12}
	b.client.Transport = transport
	return nil
}

func (b *Bot) Register(ctx context.Context) error {
	_, err := b.post(ctx, "/subscriptions", map[string]any{"url": b.webhook, "secret": b.secret, "update_types": []string{"bot_started", "message_created"}})
	return err
}

func (b *Bot) post(ctx context.Context, path string, value any) (int, error) {
	data, err := json.Marshal(value)
	if err != nil {
		return 0, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, b.endpoint+path, bytes.NewReader(data))
	if err != nil {
		return 0, err
	}
	req.Header.Set("Authorization", b.token)
	req.Header.Set("Content-Type", "application/json")
	res, err := b.client.Do(req)
	if err != nil {
		return 0, err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		var failure struct{ Code string }
		if json.NewDecoder(io.LimitReader(res.Body, 4096)).Decode(&failure) == nil && failure.Code == "attachment.not.ready" {
			return res.StatusCode, errProcessing
		}
		return res.StatusCode, fmt.Errorf("MAX returned status %d", res.StatusCode)
	}
	var result struct {
		Success *bool `json:"success"`
	}
	if err = json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&result); err != nil {
		return res.StatusCode, err
	}
	if result.Success != nil && !*result.Success {
		return res.StatusCode, errors.New("MAX request rejected")
	}
	return res.StatusCode, nil
}
