package main

import (
	"context"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"time"
)

const mockChannelID = "mock"

type mockChannel struct {
	db     *sql.DB
	secret []byte
}

type mockNotice struct {
	OrderID     string `json:"orderId"`
	AmountMinor int32  `json:"amountMinor"`
	Currency    string `json:"currency"`
}

func (m mockChannel) prepare(_ context.Context, order paymentOrder) (json.RawMessage, error) {
	return json.Marshal(map[string]string{
		"method": "POST",
		"action": "/api/pay/v1/orders/" + order.id + "/simulate",
	})
}

func (m mockChannel) check(ctx context.Context, order paymentOrder) (channelStatus, error) {
	var result channelStatus
	var amount, paidAt sql.NullInt64
	var currency sql.NullString
	err := m.db.QueryRowContext(ctx, "SELECT * FROM pay.inspect_mock_order($1)", order.id).
		Scan(&result.closed, &amount, &currency, &paidAt)
	if paidAt.Valid {
		result.receipt = &paymentReceipt{order.id, order.id, int32(amount.Int64), currency.String, paidAt.Int64}
	}
	return result, err
}

func (m mockChannel) reconcileClosedPayments(ctx context.Context, interval int) {
	timer := time.NewTicker(time.Duration(interval) * time.Second)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-timer.C:
			query, cancel := context.WithTimeout(ctx, 5*time.Second)
			err := m.checkClosedPayments(query)
			cancel()
			if err != nil {
				log.Printf("Closed order ledger reconciliation failed: %v", err)
			}
		}
	}
}

func (m mockChannel) checkClosedPayments(ctx context.Context) error {
	rows, err := m.db.QueryContext(ctx, "SELECT order_id::text FROM pay.reconcile_mock_closed_payments() AS order_id")
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return err
		}
		log.Printf("Closed order payment discovered by ledger reconciliation, orderId=%s", id)
	}
	return rows.Err()
}

func (m mockChannel) simulate(ctx context.Context, buyer, order string) error {
	var status string
	if err := m.db.QueryRowContext(ctx, "SELECT pay.simulate_payment($1, $2)", order, buyer).Scan(&status); err != nil {
		return err
	}
	switch status {
	case "MISSING":
		return apiError(http.StatusNotFound)
	case "RECORDED":
		return nil
	default:
		return paymentConflict(status)
	}
}

func (m mockChannel) receipt(ctx context.Context, order string) (paymentReceipt, error) {
	receipt := paymentReceipt{orderID: order, transactionID: order}
	err := m.db.QueryRowContext(ctx, "SELECT amount_minor, currency, paid_at FROM pay.mock_receipts WHERE order_id = $1",
		order).Scan(&receipt.amountMinor, &receipt.currency, &receipt.paidAt)
	if errors.Is(err, sql.ErrNoRows) {
		return receipt, apiError(http.StatusConflict)
	}
	return receipt, err
}

func (m mockChannel) simulatedCallback(ctx context.Context, order string) (paymentReceipt, error) {
	value, err := m.receipt(ctx, order)
	if err != nil {
		return value, err
	}
	if value.currency != "CNY" {
		return value, paymentConflict("PAYMENT_CURRENCY_MISMATCH")
	}
	body, err := json.Marshal(mockNotice{order, value.amountMinor, value.currency})
	if err != nil {
		return value, err
	}
	return m.verifyCallback(ctx, body, hex.EncodeToString(sign(m.secret, body)))
}

func (m mockChannel) verifyCallback(ctx context.Context, body []byte, signature string) (paymentReceipt, error) {
	if !verify(m.secret, body, signature) {
		return paymentReceipt{}, apiError(http.StatusUnauthorized)
	}
	var notice mockNotice
	if decodeJSON(body, &notice, "orderId", "amountMinor", "currency") != nil || !orderID.MatchString(notice.OrderID) ||
		notice.AmountMinor < 1 || notice.Currency != "CNY" {
		return paymentReceipt{}, apiError(http.StatusBadRequest)
	}
	receipt, err := m.receipt(ctx, notice.OrderID)
	if err == nil && (receipt.amountMinor != notice.AmountMinor || receipt.currency != notice.Currency) {
		return receipt, apiError(http.StatusConflict)
	}
	return receipt, err
}

func (s server) simulate(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	notify := r.URL.Query().Get("notify")
	if !orderID.MatchString(id) || (notify != "" && notify != "true" && notify != "false") {
		return nil, apiError(http.StatusBadRequest)
	}
	ctx := r.Context()
	if err := s.mock.simulate(ctx, buyer, id); err != nil {
		return nil, err
	}
	if notify != "false" {
		receipt, err := s.mock.simulatedCallback(ctx, id)
		if err != nil {
			return nil, err
		}
		if err := s.orders.confirm(ctx, mockChannelID, receipt, "CALLBACK"); err != nil {
			return nil, err
		}
	}
	return s.orders.find(ctx, buyer, id)
}

func (s server) notify(w http.ResponseWriter, r *http.Request) error {
	body, err := readBody(r)
	if err != nil {
		return err
	}
	receipt, err := s.mock.verifyCallback(r.Context(), body, r.Header.Get("X-Pay-Signature"))
	if err != nil {
		return err
	}
	if err := s.orders.confirm(r.Context(), mockChannelID, receipt, "CALLBACK"); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}
