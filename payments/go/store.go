package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"log"
	"net/http"
)

type store struct{ db *sql.DB }

type orderSnapshot struct {
	paymentOrder
	channelID string
	status    string
	response  json.RawMessage
}

func (o orderSnapshot) open() bool { return o.status == "CREATED" || o.status == "PENDING" }

func (s store) result(ctx context.Context, query string, args ...any) (json.RawMessage, error) {
	var result sql.NullString
	err := s.db.QueryRowContext(ctx, query, args...).Scan(&result)
	return json.RawMessage(result.String), err
}

func (s store) reserve(ctx context.Context, buyer, product, channelID string, ttl, interval int) (orderSnapshot, error) {
	var id sql.NullString
	err := s.db.QueryRowContext(ctx, "SELECT pay.reserve_order($1, $2, $3, $4, $5)::text",
		buyer, product, ttl, interval, channelID).Scan(&id)
	if err != nil {
		return orderSnapshot{}, err
	}
	if !id.Valid {
		return orderSnapshot{}, apiError(http.StatusNotFound)
	}
	return s.snapshot(ctx, id.String)
}

func (s store) snapshot(ctx context.Context, id string) (orderSnapshot, error) {
	order := orderSnapshot{paymentOrder: paymentOrder{id: id}}
	var response string
	err := s.db.QueryRowContext(ctx, `
		SELECT product_name, amount_minor, currency, expires_at, expires_at <= pay.epoch_now(),
		       cancel_requested_at IS NOT NULL, payment_channel, status, pay.order_response(o)::text
		FROM pay.orders o WHERE id = $1`, id).Scan(&order.productName, &order.amountMinor, &order.currency,
		&order.expiresAt, &order.expired, &order.cancelRequested, &order.channelID, &order.status, &response)
	order.response = json.RawMessage(response)
	return order, err
}

func (s store) prepare(ctx context.Context, order string, form json.RawMessage) (json.RawMessage, error) {
	return s.result(ctx, "SELECT pay.prepare_order($1, $2::jsonb)::text", order, string(form))
}

func (s store) catalog(ctx context.Context) (json.RawMessage, error) {
	return s.result(ctx, "SELECT pay.catalog()::text")
}

func (s store) list(ctx context.Context, buyer string) (json.RawMessage, error) {
	return s.result(ctx, "SELECT pay.list_orders($1)::text", buyer)
}

func (s store) entitlements(ctx context.Context, buyer string) (json.RawMessage, error) {
	return s.result(ctx, "SELECT pay.entitlements($1)::text", buyer)
}

func (s store) find(ctx context.Context, buyer, order string) (json.RawMessage, error) {
	result, err := s.result(ctx, "SELECT pay.find_order($1, $2)::text", order, buyer)
	if err == nil && len(result) == 0 {
		return nil, apiError(http.StatusNotFound)
	}
	return result, err
}

func (s store) cancel(ctx context.Context, buyer, order string) (json.RawMessage, error) {
	result, err := s.result(ctx, "SELECT pay.request_order_cancellation($1, $2)::text", order, buyer)
	if err == nil && len(result) == 0 {
		return nil, apiError(http.StatusNotFound)
	}
	return result, err
}

func (s store) confirm(ctx context.Context, channelID string, receipt paymentReceipt, source string) error {
	var outcome string
	err := s.db.QueryRowContext(ctx, "SELECT pay.payment_evidence_outcome($1, $2, $3, $4, $5, $6, $7)",
		receipt.orderID, channelID, receipt.transactionID, receipt.amountMinor, receipt.currency, receipt.paidAt, source).Scan(&outcome)
	if err != nil {
		return err
	}
	switch outcome {
	case "CONFIRMED", "ANOMALY_KNOWN":
		return nil
	case "ANOMALY_RECORDED":
		log.Printf("Closed order payment discovered, orderId=%s, channel=%s, source=%s", receipt.orderID, channelID, source)
		return nil
	default:
		return paymentConflict(outcome)
	}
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

func (s store) advance(ctx context.Context, order orderSnapshot, closed bool, interval int) error {
	_, err := s.db.ExecContext(ctx, "SELECT pay.advance_check($1, $2, $3, $4, $5)",
		order.id, order.channelID, closed, interval, order.cancelRequested)
	return err
}

func (s store) claim(ctx context.Context, order string, leaseSeconds int) (bool, error) {
	var claimed bool
	err := s.db.QueryRowContext(ctx, "SELECT pay.claim_order_check($1, $2)", order, leaseSeconds).Scan(&claimed)
	return claimed, err
}

func (s store) ready(ctx context.Context) (bool, error) {
	var ready bool
	err := s.db.QueryRowContext(ctx, `
		SELECT to_regprocedure('pay.claim_order_check(uuid,integer)') IS NOT NULL
		AND to_regprocedure('pay.claim_refund(uuid,integer)') IS NOT NULL
		AND to_regprocedure('pay.submit_order_feedback(uuid,text,text,text)') IS NOT NULL
		AND to_regprocedure('pay.request_order_cancellation(uuid,text)') IS NOT NULL
		AND to_regprocedure('pay.payment_evidence_outcome(uuid,text,text,integer,text,bigint,text)') IS NOT NULL`).Scan(&ready)
	return ready, err
}
