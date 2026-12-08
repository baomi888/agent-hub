package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"net/http"
)

type store struct {
	db           *sql.DB
	ttlSeconds   int
	checkSeconds int
}

func (s store) result(ctx context.Context, query string, args ...any) (json.RawMessage, error) {
	var result sql.NullString
	err := s.db.QueryRowContext(ctx, query, args...).Scan(&result)
	return json.RawMessage(result.String), err
}

func (s store) checkout(ctx context.Context, buyer, product string) (json.RawMessage, error) {
	var order sql.NullString
	err := s.db.QueryRowContext(ctx, "SELECT pay.reserve_order($1, $2, $3, $4)::text",
		buyer, product, s.ttlSeconds, s.checkSeconds).Scan(&order)
	if err != nil {
		return nil, err
	}
	if !order.Valid {
		return nil, apiError(http.StatusNotFound)
	}
	form, err := json.Marshal(map[string]string{
		"method": "POST",
		"action": "/api/pay/v1/orders/" + order.String + "/simulate",
	})
	if err != nil {
		return nil, err
	}
	return s.result(ctx, "SELECT pay.prepare_order($1, $2::jsonb)::text", order.String, string(form))
}

func (s store) find(ctx context.Context, buyer, order string) (json.RawMessage, error) {
	result, err := s.result(ctx, "SELECT pay.find_order($1, $2)::text", order, buyer)
	if err == nil && len(result) == 0 {
		return nil, apiError(http.StatusNotFound)
	}
	return result, err
}

func (s store) simulate(ctx context.Context, buyer, order string) error {
	var status string
	if err := s.db.QueryRowContext(ctx, "SELECT pay.simulate_payment($1, $2)", order, buyer).Scan(&status); err != nil {
		return err
	}
	switch status {
	case "MISSING":
		return apiError(http.StatusNotFound)
	case "RECORDED":
		return nil
	default:
		return apiError(http.StatusConflict)
	}
}

func (s store) mockNotice(ctx context.Context, order string) (paymentNotice, error) {
	notice := paymentNotice{OrderID: order}
	err := s.db.QueryRowContext(ctx, "SELECT amount_minor, currency FROM pay.mock_receipts WHERE order_id = $1",
		order).Scan(&notice.AmountMinor, &notice.Currency)
	return notice, err
}

func (s store) confirm(ctx context.Context, notice paymentNotice) error {
	var ok bool
	err := s.db.QueryRowContext(ctx, "SELECT pay.confirm_payment($1, $2, $3)",
		notice.OrderID, notice.AmountMinor, notice.Currency).Scan(&ok)
	if err == nil && !ok {
		return apiError(http.StatusConflict)
	}
	return err
}

func (s store) dueOrders(ctx context.Context) ([]string, error) {
	rows, err := s.db.QueryContext(ctx, `
		SELECT id::text FROM pay.orders WHERE status IN ('CREATED', 'PENDING')
		AND next_check_at <= floor(extract(epoch FROM statement_timestamp()))::bigint
		ORDER BY next_check_at, id LIMIT 100`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var due []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		due = append(due, id)
	}
	return due, rows.Err()
}

func (s store) reconcile(ctx context.Context, order string) error {
	_, err := s.db.ExecContext(ctx, "SELECT pay.reconcile($1, $2)", order, s.checkSeconds)
	return err
}
