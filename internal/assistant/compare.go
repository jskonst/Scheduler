package assistant

import (
	"context"
	"encoding/hex"
	"strings"
)

func (c *Client) Compare(ctx context.Context, text, version string) ([]Analysis, error) {
	if _, err := hex.DecodeString(version); err != nil || len(version) != 64 || looksSensitive(text) {
		return nil, ErrInvalid
	}
	input := Request{Text: text, Context: "free"}
	actual, err := c.Parse(ctx, input)
	if err != nil {
		return nil, err
	}
	other := *c
	other.endpoint = strings.TrimSuffix(c.endpoint, "/parse") + "/candidate/" + version
	proposed, err := other.Parse(ctx, input)
	if err != nil {
		return nil, err
	}
	if proposed.Version != version {
		return nil, ErrProtocol
	}
	return []Analysis{actual, proposed}, nil
}
