package assistant

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"net/url"
	"strings"
)

func AccessSecret() string {
	var data [24]byte
	rand.Read(data[:])
	return base64.RawURLEncoding.EncodeToString(data[:])
}

func AccessHash(value string) string {
	hash := sha256.Sum256([]byte(value))
	return hex.EncodeToString(hash[:])
}

func (e *Engine) AccessURL(ctx context.Context, channel, user string) (string, error) {
	u, err := url.Parse(e.PublicURL)
	if err != nil || u.Host == "" || u.Scheme != "https" && u.Hostname() != "127.0.0.1" && u.Hostname() != "localhost" {
		return "", ErrInvalid
	}
	token := AccessSecret()
	err = oneAccess(ctx, e, AccessHash(token), channel, user)
	if err != nil {
		return "", err
	}
	return accountURL(u, token), nil
}

func (e *Engine) DownloadURL(ctx context.Context, user, university string, files []File) (string, error) {
	u, err := url.Parse(e.PublicURL)
	if err != nil || u.Host == "" || u.Scheme != "https" || len(files) == 0 || len(files) > 5 {
		return "", ErrInvalid
	}
	data, err := json.Marshal(files)
	if err != nil || len(data) > 16<<20 {
		return "", ErrInvalid
	}
	token := AccessSecret()
	res, err := e.DB.ExecContext(ctx, `INSERT INTO scheduler_access(token_hash,channel,account_id,purpose,state)
	SELECT $1,'max',a.id,'download',jsonb_build_object('files',$4::jsonb,'university',$3::text,'max',a.max_id)
	FROM scheduler_accounts a JOIN users u ON a.owner_id=u.id JOIN messenger_catalog mc ON mc.channel='max' AND mc.university_id=$3
	WHERE NOT u.bot_blocked AND a.max_id::text=$2 AND (SELECT count(*) FROM scheduler_access s WHERE s.account_id=a.id AND expires_at>now() AND purpose='download')<3`, AccessHash(token), user, university, data)
	if err != nil {
		return "", err
	}
	if n, err := res.RowsAffected(); err != nil || n != 1 {
		return "", ErrInvalid
	}
	return accountURL(u, token), nil
}

func accountURL(u *url.URL, token string) string {
	u.Path = strings.TrimSuffix(u.Path, "/") + "/app"
	u.Fragment = "account=" + token
	u.RawQuery = ""
	return u.String()
}

func oneAccess(ctx context.Context, e *Engine, hash, channel, user string) error {
	r, err := e.DB.ExecContext(ctx, `INSERT INTO scheduler_access(token_hash,channel,account_id,purpose) SELECT $1,$2,a.id,'session' FROM scheduler_accounts a JOIN users u ON a.owner_id=u.id JOIN messenger_settings m ON m.channel=$2 AND m.enabled WHERE NOT u.bot_blocked AND CASE WHEN $2='max' THEN a.max_id::text=$3 ELSE a.owner_id=$3 END AND (SELECT count(*) FROM scheduler_access s WHERE s.account_id=a.id AND expires_at>now() AND purpose='session')<10`, hash, channel, user)
	if err != nil {
		return err
	}
	n, err := r.RowsAffected()
	if err == nil && n == 0 {
		return ErrInvalid
	}
	return err
}
