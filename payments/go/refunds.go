package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"time"
)

type refundRequest struct {
	id, orderID, channelID, currency, transactionID string
	amountMinor                                     int32
}

type refundResult struct {
	id, currency, status string
	amountMinor          int32
}

type refundChannel interface {
	// Retried submissions must use the same refund ID and parameters.
	submitRefund(context.Context, refundRequest) error
	// A missing or nonfinal result stays in PROCESSING.
	refundResult(context.Context, string) (*refundResult, error)
}

type refundService struct {
	store
	channels     map[string]refundChannel
	checkSeconds int
}

func (s refundService) request(ctx context.Context, buyer, order string) (json.RawMessage, error) {
	var channel string
	err := s.db.QueryRowContext(ctx, "SELECT payment_channel FROM pay.orders WHERE id = $1 AND user_id = $2",
		order, buyer).Scan(&channel)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, apiError(http.StatusNotFound)
	}
	if err != nil {
		return nil, err
	}
	if s.channels[channel] == nil {
		return nil, apiError(http.StatusConflict)
	}
	var outcome string
	var payload sql.NullString
	err = s.db.QueryRowContext(ctx, "SELECT outcome, response::text FROM pay.reserve_refund($1, $2, $3)",
		order, buyer, channel).Scan(&outcome, &payload)
	if err != nil {
		return nil, err
	}
	switch outcome {
	case "OK":
		return json.RawMessage(payload.String), nil
	case "MISSING":
		return nil, apiError(http.StatusNotFound)
	default:
		return nil, apiError(http.StatusConflict)
	}
}

func (s refundService) findRefund(ctx context.Context, buyer, id string) (json.RawMessage, error) {
	value, err := s.result(ctx, "SELECT pay.find_refund($1, $2)::text", id, buyer)
	if err == nil && len(value) == 0 {
		return nil, apiError(http.StatusNotFound)
	}
	return value, err
}

func (s refundService) finish(ctx context.Context, channel string, result refundResult) error {
	var ok bool
	err := s.db.QueryRowContext(ctx, "SELECT pay.finish_refund($1, $2, $3, $4, $5)",
		result.id, channel, result.amountMinor, result.currency, result.status).Scan(&ok)
	if err == nil && !ok {
		return apiError(http.StatusConflict)
	}
	return err
}

func (s refundService) sweep(ctx context.Context) {
	ticker := time.NewTicker(time.Duration(s.checkSeconds) * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			query, cancel := context.WithTimeout(ctx, 5*time.Second)
			ids, err := s.dueRefunds(query)
			cancel()
			if err != nil {
				log.Printf("Refund reconciliation scan: %v", err)
			}
			for _, id := range ids {
				if err := s.check(ctx, id); err != nil {
					log.Printf("Refund reconciliation failed for %s: %v", id, err)
				}
			}
		}
	}
}

func (s refundService) dueRefunds(ctx context.Context) ([]string, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT id::text FROM pay.refunds WHERE status IN ('REQUESTED', 'PROCESSING')
		AND next_check_at <= floor(extract(epoch FROM statement_timestamp()))::bigint ORDER BY next_check_at, id LIMIT 100`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var ids []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

func (s refundService) check(ctx context.Context, id string) error {
	check, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	var refund refundRequest
	err := s.db.QueryRowContext(check, `
		SELECT r.id::text, r.order_id::text, r.channel, r.currency, r.amount_minor, coalesce(c.transaction_id, '')
		FROM pay.claim_refund($1, $2) r LEFT JOIN pay.closed_payment_cases c ON c.refund_id = r.id`,
		id, max(2*s.checkSeconds, 15)).Scan(&refund.id, &refund.orderID, &refund.channelID,
		&refund.currency, &refund.amountMinor, &refund.transactionID)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	channel := s.channels[refund.channelID]
	if channel == nil {
		return apiError(http.StatusServiceUnavailable)
	}
	result, err := channel.refundResult(check, id)
	if err != nil {
		return err
	}
	if result != nil {
		if result.id != id {
			return apiError(http.StatusConflict)
		}
		return s.finish(check, refund.channelID, *result)
	}
	if err := channel.submitRefund(check, refund); err != nil {
		return err
	}
	_, err = s.db.ExecContext(check, "SELECT pay.defer_refund($1, $2)", id, s.checkSeconds)
	return err
}
