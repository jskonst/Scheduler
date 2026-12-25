package assistant

import (
	"context"
	"encoding/hex"
	"net"
	"net/http"
	"strings"
)

func Connect(port int, socket string) Parser {
	if socket == "" {
		if port == 0 {
			return nil
		}
		return NewClient(uint16(port))
	}
	client := NewClient(0)
	client.endpoint = "http://scheduler-ai/v1/parse"
	client.http.Transport = &http.Transport{DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}}
	return client
}

func (c *Client) Health(ctx context.Context) (string, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, strings.TrimSuffix(c.endpoint, "/v1/parse")+"/healthz", nil)
	if err != nil {
		return "", err
	}
	var result struct {
		Version string `json:"version"`
	}
	if err = c.send(req, &result); err != nil {
		return "", err
	}
	if _, err = hex.DecodeString(result.Version); err != nil || len(result.Version) != 64 {
		return "", ErrProtocol
	}
	return result.Version, nil
}
