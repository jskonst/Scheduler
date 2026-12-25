package assistant

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"
)

var (
	ErrInvalid     = errors.New("invalid assistant request")
	ErrUnavailable = errors.New("assistant unavailable")
	ErrProtocol    = errors.New("invalid assistant response")
)

type Request struct {
	Text    string   `json:"text"`
	Context string   `json:"context,omitempty"`
	History *History `json:"history,omitempty"`
}

type Slot struct {
	Name  string `json:"name"`
	Start int    `json:"start"`
	End   int    `json:"end"`
}

type Action struct {
	Intent string `json:"intent"`
	Start  int    `json:"start"`
	End    int    `json:"end"`
	Slots  []Slot `json:"slots"`
}

type Analysis struct {
	Schema             int       `json:"schema"`
	Version            string    `json:"version"`
	Confidence         float64   `json:"confidence"`
	Reliability        *float64  `json:"reliability,omitempty"`
	Actions            []Action  `json:"actions"`
	Question           string    `json:"question,omitempty"`
	Relation           string    `json:"relation,omitempty"`
	Reference          int       `json:"reference,omitempty"`
	TopicReference     int       `json:"topic_reference,omitempty"`
	Conflict           string    `json:"conflict,omitempty"`
	QuestionConfidence float64   `json:"question_confidence,omitempty"`
	Tracking           *Tracking `json:"tracking,omitempty"`
	Transition         string    `json:"transition,omitempty"`
	Review             string    `json:"review,omitempty"`
	Origin             *Origin   `json:"origin,omitempty"`
	Audit              *Origin   `json:"audit,omitempty"`
}

type Parser interface {
	Parse(context.Context, Request) (Analysis, error)
}

type Client struct {
	endpoint string
	http     *http.Client
}

func NewClient(port uint16) *Client {
	return &Client{endpoint: fmt.Sprintf("http://127.0.0.1:%d/v1/parse", port), http: &http.Client{
		Timeout:       time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}
}

func (c *Client) Parse(ctx context.Context, input Request) (Analysis, error) {
	if !utf8.ValidString(input.Text) || utf8.RuneCountInString(input.Text) > 1024 || strings.TrimSpace(input.Text) == "" {
		return Analysis{}, ErrInvalid
	}
	switch input.Context {
	case "", "free", "setup", "lesson":
	default:
		return Analysis{}, ErrInvalid
	}
	var result Analysis
	if err := c.post(ctx, input, &result); err != nil {
		return Analysis{}, err
	}
	if !result.valid([]rune(input.Text)) {
		return Analysis{}, ErrProtocol
	}
	return result, nil
}

func (c *Client) post(ctx context.Context, input, output any) error {
	payload, err := json.Marshal(input)
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.endpoint, bytes.NewReader(payload))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	return c.send(req, output)
}

func (c *Client) send(req *http.Request, output any) error {
	res, err := c.http.Do(req)
	if err != nil {
		return fmt.Errorf("%w: %w", ErrUnavailable, err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return ErrUnavailable
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, 32769))
	if err != nil {
		return fmt.Errorf("%w: %w", ErrUnavailable, err)
	}
	if len(data) > 32768 || !utf8.Valid(data) {
		return ErrProtocol
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if decoder.Decode(output) != nil || decoder.Decode(new(any)) != io.EOF {
		return ErrProtocol
	}
	return nil
}

func (p Analysis) clearQuestion() bool {
	live := p.Question == "next" || p.Question == "current"
	return p.QuestionConfidence >= minConfidence && len(p.Actions) == 1 && live == (p.Actions[0].Intent == "next_lesson")
}

func (p Analysis) valid(text []rune) bool {
	if p.Schema != 1 || len(p.Version) != 64 || p.Confidence < 0 || p.Confidence > 1 || len(p.Actions) == 0 || len(p.Actions) > 8 {
		return false
	}
	if _, err := hex.DecodeString(p.Version); err != nil {
		return false
	}
	if p.Reliability != nil && (*p.Reliability < 0 || *p.Reliability > 1) {
		return false
	}
	if p.QuestionConfidence < 0 || p.QuestionConfidence > 1 {
		return false
	}
	if p.Relation == "recall" || p.Tracking != nil && p.Reference != 0 {
		if p.Reference < 1 || p.Reference > historyLimit {
			return false
		}
	} else if p.Reference != 0 {
		return false
	}
	switch p.Relation {
	case "":
	case "new", "carry", "follow", "own", "detail", "repair", "recall":
		if p.Question == "" || !p.clearQuestion() {
			return false
		}
	default:
		return false
	}
	switch p.Question {
	case "":
		if p.QuestionConfidence != 0 {
			return false
		}
	case "day", "first", "last", "span", "count", "gaps", "lunch", "current", "next":
		if len(p.Actions) != 1 || (p.Actions[0].Intent != "schedule" && p.Actions[0].Intent != "next_lesson") {
			return false
		}
	default:
		return false
	}
	if p.Conflict != "" && !p.validConflict() {
		return false
	}
	if p.Tracking != nil && !p.validTracking() {
		return false
	}
	if p.Origin != nil && !p.validOrigin() {
		return false
	}
	if p.Audit != nil && !p.validAudit() {
		return false
	}
	if p.Review != "" {
		if len(p.Actions) != 1 || p.Actions[0].Intent != "schedule" || p.Confidence < minConfidence || p.Conflict != "" ||
			(p.Review != "recheck" && p.Review != "contrast" && len(p.Actions[0].Slots) != 0) {
			return false
		}
		switch p.Review {
		case "contrast":
			names := map[string]bool{}
			for _, slot := range p.Actions[0].Slots {
				names[slot.Name] = true
			}
			if p.Relation != "repair" || len(p.Actions[0].Slots) != 3 || !names["scope"] || !names["date"] || !names["group"] {
				return false
			}
		case "recheck":
			if p.Tracking == nil || *p.Tracking != (Tracking{"keep", "set", "set"}) || p.Relation != "follow" || p.TopicReference != 0 || p.Reference != 0 || p.Confidence < .95 || p.QuestionConfidence < .95 {
				return false
			}
		case "accept", "revise":
			if p.Tracking == nil || p.Relation == "" {
				return false
			}
		case "clarify":
			if p.Question != "" || p.Relation != "" || p.Tracking != nil {
				return false
			}
		default:
			return false
		}
	}
	if p.TopicReference != 0 && (p.Tracking == nil || p.Relation != "follow" || p.Reference != 0 || p.TopicReference < 2 || p.TopicReference > historyLimit) {
		return false
	}
	if p.Transition != "" {
		if p.Tracking == nil {
			return false
		}
		switch p.Transition {
		case "restore", "partial", "repair", "carry":
			if p.Relation != "carry" {
				return false
			}
		case "switch", "refine", "request":
			if p.Relation != "follow" {
				return false
			}
		default:
			return false
		}
	}
	cursor := 0
	for _, a := range p.Actions {
		switch a.Intent {
		case "unknown", "schedule", "register", "change_group", "daily_on", "daily_off", "lesson_room", "note", "export", "reminder", "teacher", "next_lesson":
		default:
			return false
		}
		if a.Start < cursor || a.End <= a.Start || a.End > len(text) || strings.TrimSpace(string(text[cursor:a.Start])) != "" {
			return false
		}
		cursor = a.Start
		for _, s := range a.Slots {
			switch s.Name {
			case "group", "university", "teacher", "role", "date", "time", "subject", "room", "note", "format", "minutes", "scope":
			default:
				return false
			}
			if s.Start < cursor || s.End <= s.Start || s.End > a.End || strings.TrimSpace(string(text[s.Start:s.End])) == "" {
				return false
			}
			cursor = s.End
		}
		cursor = a.End
	}
	return strings.TrimSpace(string(text[cursor:])) == ""
}
