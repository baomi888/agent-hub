package main

import (
	"context"
	"encoding/json"
	"log"
	"net/http"
	"time"
)

type paymentOrder struct {
	id              string
	productName     string
	amountMinor     int32
	currency        string
	expiresAt       int64
	expired         bool
	cancelRequested bool
}

type paymentReceipt struct {
	orderID       string
	transactionID string
	amountMinor   int32
	currency      string
	paidAt        int64
}

type channelStatus struct {
	closed  bool
	receipt *paymentReceipt
}

type paymentChannel interface {
	// Use the merchant order ID to make retried preparation safe.
	prepare(context.Context, paymentOrder) (json.RawMessage, error)
	// On timeout or requested cancellation, confirm closure or return a previously accepted payment.
	check(context.Context, paymentOrder) (channelStatus, error)
}

type orderService struct {
	store
	channels     map[string]paymentChannel
	defaultID    string
	ttlSeconds   int
	checkSeconds int
}

func (s orderService) checkout(ctx context.Context, buyer, product string) (json.RawMessage, error) {
	order, err := s.reserve(ctx, buyer, product, s.defaultID, s.ttlSeconds, s.checkSeconds)
	if err != nil {
		return nil, err
	}
	if order.open() && order.expired && !order.cancelRequested {
		if err := s.reconcile(ctx, order); err != nil {
			return nil, err
		}
		order, err = s.snapshot(ctx, order.id)
		if err != nil {
			return nil, err
		}
	}
	if order.status == "CLOSED" {
		order, err = s.reserve(ctx, buyer, product, s.defaultID, s.ttlSeconds, s.checkSeconds)
		if err != nil {
			return nil, err
		}
	}
	if order.open() && order.expired && !order.cancelRequested {
		return nil, apiError(http.StatusConflict)
	}
	if order.status != "CREATED" || order.cancelRequested {
		return order.response, nil
	}
	channel := s.channels[order.channelID]
	if channel == nil {
		return nil, apiError(http.StatusServiceUnavailable)
	}
	form, err := channel.prepare(ctx, order.paymentOrder)
	if err != nil {
		return nil, err
	}
	return s.prepare(ctx, order.id, form)
}

func (s orderService) reconcile(ctx context.Context, order orderSnapshot) error {
	if !order.open() {
		return nil
	}
	channel := s.channels[order.channelID]
	if channel == nil {
		return apiError(http.StatusServiceUnavailable)
	}
	status, err := channel.check(ctx, order.paymentOrder)
	if err != nil {
		return err
	}
	if status.receipt != nil {
		if status.receipt.orderID != order.id {
			return apiError(http.StatusConflict)
		}
		return s.confirm(ctx, order.channelID, *status.receipt, "QUERY")
	}
	return s.advance(ctx, order, status.closed, s.checkSeconds)
}

func (s orderService) checkOrders(ctx context.Context) {
	timer := time.NewTicker(time.Duration(s.checkSeconds) * time.Second)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-timer.C:
			batch, cancel := context.WithTimeout(ctx, 5*time.Second)
			due, err := s.dueOrders(batch)
			cancel()
			if err != nil {
				log.Printf("Order reconciliation scan: %v", err)
			}
			for _, id := range due {
				if err := s.checkClaimedOrder(ctx, id); err != nil {
					log.Printf("Order reconciliation failed for %s: %v", id, err)
				}
			}
		}
	}
}

func (s orderService) checkClaimedOrder(ctx context.Context, id string) error {
	check, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	claimed, err := s.claim(check, id, max(2*s.checkSeconds, 15))
	if err != nil || !claimed {
		return err
	}
	order, err := s.snapshot(check, id)
	if err != nil {
		return err
	}
	return s.reconcile(check, order)
}
