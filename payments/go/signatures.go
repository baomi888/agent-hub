package main

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"regexp"
	"strings"
	"time"
)

var accountID = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)
var orderID = regexp.MustCompile(`(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)
var productID = regexp.MustCompile(`^[a-z0-9-]{1,60}$`)
var signatureHex = regexp.MustCompile(`^[0-9a-f]{64}$`)

type paymentNotice struct {
	OrderID     string `json:"orderId"`
	AmountMinor int32  `json:"amountMinor"`
	Currency    string `json:"currency"`
}

func verify(key []byte, body []byte, signature string) bool {
	if !signatureHex.MatchString(signature) {
		return false
	}
	value, err := hex.DecodeString(signature)
	if err != nil {
		return false
	}
	return hmac.Equal(sign(key, body), value)
}

func sign(key []byte, body []byte) []byte {
	mac := hmac.New(sha256.New, key)
	mac.Write(body)
	return mac.Sum(nil)
}

func (s settings) identify(header string) (string, error) {
	const prefix = "Bearer "
	denied := apiError(http.StatusUnauthorized)
	if !strings.HasPrefix(header, prefix) || len(header) > 2048 {
		return "", denied
	}
	encoded, signature, ok := strings.Cut(strings.TrimPrefix(header, prefix), ".")
	if !ok || !verify(s.identitySecret, []byte(encoded), signature) {
		return "", denied
	}
	data, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil {
		return "", denied
	}
	var credential struct {
		Subject  string `json:"sub"`
		Audience string `json:"aud"`
		Expiry   int64  `json:"exp"`
	}
	now := time.Now().Unix()
	if decodeJSON(data, &credential, "sub", "aud", "exp") != nil || !accountID.MatchString(credential.Subject) ||
		credential.Audience != "zhisui-pay" || credential.Expiry <= now || credential.Expiry > now+300 {
		return "", denied
	}
	return credential.Subject, nil
}

func decodeJSON(body []byte, destination any, keys ...string) error {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(body, &fields); err != nil {
		return err
	}
	if len(fields) != len(keys) {
		return errors.New("unexpected JSON field count")
	}
	for _, key := range keys {
		if _, ok := fields[key]; !ok {
			return errors.New("missing required JSON field")
		}
	}
	return json.Unmarshal(body, destination)
}
