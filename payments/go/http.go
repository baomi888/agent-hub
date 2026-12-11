package main

import (
	"context"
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
	orders   orderService
	refunds  refundService
	settings settings
	mock     *mockChannel
}

type apiError int

func (e apiError) Error() string { return http.StatusText(int(e)) }

type paymentConflict string

func (e paymentConflict) Error() string { return string(e) }

type handler func(http.ResponseWriter, *http.Request) error
type userHandler func(*http.Request, string) (json.RawMessage, error)

func (s server) routes(webRoot string) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", run(s.health))
	mux.HandleFunc("GET "+api+"/config", run(func(w http.ResponseWriter, _ *http.Request) error {
		return json.NewEncoder(w).Encode(map[string]string{"hubOrigin": s.settings.hubOrigin})
	}))
	mux.HandleFunc("GET "+api+"/products", run(func(w http.ResponseWriter, r *http.Request) error {
		result, err := s.orders.catalog(r.Context())
		if err != nil {
			return err
		}
		_, err = w.Write(result)
		return err
	}))
	mux.HandleFunc("POST "+api+"/orders", s.requireUser(s.checkout))
	mux.HandleFunc("POST "+api+"/orders/{id}/cancel", s.requireUser(s.cancelPayment))
	mux.HandleFunc("POST "+api+"/orders/{id}/refunds", s.requireUser(s.requestRefund))
	mux.HandleFunc("GET "+api+"/orders/{id}/feedback", s.requireUser(s.listFeedback))
	mux.HandleFunc("POST "+api+"/orders/{id}/feedback", s.requireUser(s.submitFeedback))
	mux.HandleFunc("GET "+api+"/refunds/{id}", s.requireUser(s.getRefund))
	mux.HandleFunc("GET "+api+"/orders", s.requireUser(func(r *http.Request, buyer string) (json.RawMessage, error) {
		return s.orders.list(r.Context(), buyer)
	}))
	mux.HandleFunc("GET "+api+"/orders/{id}", s.requireUser(func(r *http.Request, buyer string) (json.RawMessage, error) {
		id := r.PathValue("id")
		if !orderID.MatchString(id) {
			return nil, apiError(http.StatusBadRequest)
		}
		return s.orders.find(r.Context(), buyer, id)
	}))
	mux.HandleFunc("GET "+api+"/entitlements", s.requireUser(func(r *http.Request, buyer string) (json.RawMessage, error) {
		return s.orders.entitlements(r.Context(), buyer)
	}))
	if s.mock != nil {
		mux.HandleFunc("POST "+api+"/orders/{id}/simulate", s.requireUser(s.simulate))
		mux.HandleFunc("POST "+api+"/channels/mock/notify", run(s.notify))
		mux.HandleFunc("POST "+api+"/channels/mock/refund-notify", run(s.refundNotify))
	}
	for route, filename := range map[string]string{
		"/{$}":          "index.html",
		"/app.js":       "app.js",
		"/style.css":    "style.css",
		"/v2/shop.html": "v2/shop.html",
		"/v2/shop.css":  "v2/shop.css",
		"/v2/shop.js":   "v2/shop.js",
		"/v2/brand.png": "v2/brand.png",
	} {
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
	return s.orders.checkout(r.Context(), buyer, input.ProductID)
}

func (s server) cancelPayment(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	if !orderID.MatchString(id) || !hasEmptyBody(r) {
		return nil, apiError(http.StatusBadRequest)
	}
	return s.orders.cancel(r.Context(), buyer, id)
}

func (s server) health(w http.ResponseWriter, r *http.Request) error {
	ok, err := s.orders.ready(r.Context())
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
			var conflict paymentConflict
			if errors.As(err, &conflict) {
				w.WriteHeader(http.StatusConflict)
				_ = json.NewEncoder(w).Encode(map[string]string{"error": http.StatusText(http.StatusConflict), "code": string(conflict)})
				return
			}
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

func hasEmptyBody(r *http.Request) bool {
	var body [1]byte
	_, err := io.ReadFull(r.Body, body[:])
	return err == io.EOF
}
