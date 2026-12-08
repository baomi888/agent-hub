package main

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"mime"
	"net/http"
	"path/filepath"
	"time"
)

const api = "/api/pay/v1"

type server struct {
	store    store
	settings settings
}

type apiError int

func (e apiError) Error() string { return http.StatusText(int(e)) }

type handler func(http.ResponseWriter, *http.Request) error
type userHandler func(*http.Request, string) (json.RawMessage, error)

func (s server) routes(webRoot string) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", run(s.health))
	mux.HandleFunc("GET "+api+"/config", run(func(w http.ResponseWriter, _ *http.Request) error {
		return json.NewEncoder(w).Encode(map[string]string{"hubOrigin": s.settings.hubOrigin})
	}))
	mux.HandleFunc("GET "+api+"/products", run(func(w http.ResponseWriter, r *http.Request) error {
		result, err := s.store.result(r.Context(), "SELECT pay.catalog()::text")
		if err != nil {
			return err
		}
		_, err = w.Write(result)
		return err
	}))
	mux.HandleFunc("POST "+api+"/orders", s.requireUser(s.checkout))
	mux.HandleFunc("GET "+api+"/orders", s.requireUser(func(r *http.Request, buyer string) (json.RawMessage, error) {
		return s.store.result(r.Context(), "SELECT pay.list_orders($1)::text", buyer)
	}))
	mux.HandleFunc("GET "+api+"/orders/{id}", s.requireUser(func(r *http.Request, buyer string) (json.RawMessage, error) {
		id := r.PathValue("id")
		if !orderID.MatchString(id) {
			return nil, apiError(http.StatusBadRequest)
		}
		return s.store.find(r.Context(), buyer, id)
	}))
	mux.HandleFunc("POST "+api+"/orders/{id}/simulate", s.requireUser(s.simulate))
	mux.HandleFunc("GET "+api+"/entitlements", s.requireUser(func(r *http.Request, buyer string) (json.RawMessage, error) {
		return s.store.result(r.Context(), "SELECT pay.entitlements($1)::text", buyer)
	}))
	mux.HandleFunc("POST "+api+"/channels/mock/notify", run(s.notify))
	for route, filename := range map[string]string{"/{$}": "index.html", "/app.js": "app.js", "/style.css": "style.css"} {
		mux.HandleFunc("GET "+route, func(w http.ResponseWriter, r *http.Request) {
			http.ServeFile(w, r, filepath.Join(webRoot, filename))
		})
	}
	return mux
}

func (s server) requireUser(fn userHandler) http.HandlerFunc {
	return run(func(w http.ResponseWriter, r *http.Request) error {
		buyer, err := s.settings.identify(r.Header.Get("Authorization"))
		if err != nil {
			return err
		}
		value, err := fn(r, buyer)
		if err != nil {
			return err
		}
		_, err = w.Write(value)
		return err
	})
}

func (s server) checkout(r *http.Request, buyer string) (json.RawMessage, error) {
	body, err := readBody(r)
	if err != nil {
		return nil, err
	}
	var input struct {
		ProductID string `json:"productId"`
	}
	if decodeJSON(body, &input, "productId") != nil || !productID.MatchString(input.ProductID) {
		return nil, apiError(http.StatusBadRequest)
	}
	return s.store.checkout(r.Context(), buyer, input.ProductID)
}

func (s server) simulate(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	notify := r.URL.Query().Get("notify")
	if !orderID.MatchString(id) || (notify != "" && notify != "true" && notify != "false") {
		return nil, apiError(http.StatusBadRequest)
	}
	ctx := r.Context()
	if err := s.store.simulate(ctx, buyer, id); err != nil {
		return nil, err
	}
	if notify != "false" {
		notice, err := s.store.mockNotice(ctx, id)
		if err != nil {
			return nil, err
		}
		body, err := json.Marshal(notice)
		if err != nil {
			return nil, err
		}
		signature := hex.EncodeToString(sign(s.settings.callbackSecret, body))
		if err := s.confirmNotice(ctx, body, signature); err != nil {
			return nil, err
		}
	}
	return s.store.find(ctx, buyer, id)
}

func (s server) notify(w http.ResponseWriter, r *http.Request) error {
	body, err := readBody(r)
	if err != nil {
		return err
	}
	if err := s.confirmNotice(r.Context(), body, r.Header.Get("X-Pay-Signature")); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

func (s server) confirmNotice(ctx context.Context, body []byte, signature string) error {
	if !verify(s.settings.callbackSecret, body, signature) {
		return apiError(http.StatusUnauthorized)
	}
	var notice paymentNotice
	if decodeJSON(body, &notice, "orderId", "amountMinor", "currency") != nil || !orderID.MatchString(notice.OrderID) ||
		notice.AmountMinor < 1 || notice.Currency != "CNY" {
		return apiError(http.StatusBadRequest)
	}
	return s.store.confirm(ctx, notice)
}

func (s server) health(w http.ResponseWriter, r *http.Request) error {
	var ok bool
	err := s.store.db.QueryRowContext(r.Context(),
		"SELECT to_regprocedure('pay.entitlements(text)') IS NOT NULL").Scan(&ok)
	if err != nil {
		return err
	}
	if !ok {
		return apiError(http.StatusServiceUnavailable)
	}
	return json.NewEncoder(w).Encode(map[string]string{"status": "ok"})
}

func run(fn handler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Type", "application/json")
		ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		if err := fn(w, r.WithContext(ctx)); err != nil {
			var failure apiError
			if !errors.As(err, &failure) {
				log.Printf("Payment request failed for %s: %v", r.Pattern, err)
				failure = apiError(http.StatusServiceUnavailable)
			}
			w.WriteHeader(int(failure))
			_ = json.NewEncoder(w).Encode(map[string]string{"error": failure.Error()})
		}
	}
}

func readBody(r *http.Request) ([]byte, error) {
	mediaType, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || mediaType != "application/json" {
		return nil, apiError(http.StatusUnsupportedMediaType)
	}
	const limit = 8192
	body, readErr := io.ReadAll(io.LimitReader(r.Body, limit+1))
	if readErr != nil {
		return nil, apiError(http.StatusBadRequest)
	}
	if len(body) > limit {
		return nil, apiError(http.StatusRequestEntityTooLarge)
	}
	return body, nil
}

func (s server) checkOrders(ctx context.Context) {
	interval := time.Duration(s.settings.checkSeconds) * time.Second
	timer := time.NewTicker(interval)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-timer.C:
			batch, cancel := context.WithTimeout(ctx, 10*time.Second)
			due, err := s.store.dueOrders(batch)
			if err != nil {
				log.Printf("Order reconciliation scan: %v", err)
			}
			for _, id := range due {
				if err := s.store.reconcile(batch, id); err != nil {
					log.Printf("Order reconciliation failed for %s: %v", id, err)
				}
			}
			cancel()
		}
	}
}
