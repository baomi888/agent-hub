package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"net/http"
)

func (m mockChannel) submitRefund(ctx context.Context, refund refundRequest) error {
	_, err := m.db.ExecContext(ctx, `INSERT INTO pay.mock_refund_receipts (refund_id, amount_minor, currency)
		SELECT id, amount_minor, currency FROM pay.refunds WHERE id = $1 AND channel = 'mock' AND status = 'PROCESSING'
		ON CONFLICT (refund_id) DO NOTHING`, refund.id)
	return err
}

func (m mockChannel) refundResult(ctx context.Context, id string) (*refundResult, error) {
	result := refundResult{id: id, status: "SUCCEEDED"}
	err := m.db.QueryRowContext(ctx, "SELECT currency, amount_minor FROM pay.mock_refund_receipts WHERE refund_id = $1", id).
		Scan(&result.currency, &result.amountMinor)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	return &result, err
}

func (s server) requestRefund(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	var body [1]byte
	if _, err := io.ReadFull(r.Body, body[:]); err != io.EOF || !orderID.MatchString(id) {
		return nil, apiError(http.StatusBadRequest)
	}
	return s.refunds.request(r.Context(), buyer, id)
}

func (s server) getRefund(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	if !orderID.MatchString(id) {
		return nil, apiError(http.StatusBadRequest)
	}
	return s.refunds.findRefund(r.Context(), buyer, id)
}

func (s server) refundNotify(w http.ResponseWriter, r *http.Request) error {
	body, err := readBody(r)
	if err != nil {
		return err
	}
	if !verify(s.mock.secret, body, r.Header.Get("X-Pay-Signature")) {
		return apiError(http.StatusUnauthorized)
	}
	var notice struct {
		ID          string `json:"refundId"`
		AmountMinor int32  `json:"amountMinor"`
		Currency    string `json:"currency"`
	}
	if decodeJSON(body, &notice, "refundId", "amountMinor", "currency") != nil || !orderID.MatchString(notice.ID) ||
		notice.AmountMinor < 1 || notice.Currency != "CNY" {
		return apiError(http.StatusBadRequest)
	}
	result, err := s.mock.refundResult(r.Context(), notice.ID)
	if err != nil {
		return err
	}
	if result == nil || result.amountMinor != notice.AmountMinor || result.currency != notice.Currency {
		return apiError(http.StatusConflict)
	}
	if err := s.refunds.finish(r.Context(), mockChannelID, *result); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}
