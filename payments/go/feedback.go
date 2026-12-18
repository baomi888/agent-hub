package main

import (
	"encoding/json"
	"net/http"
	"strings"
	"unicode/utf8"
)

func (s server) listFeedback(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	if !orderID.MatchString(id) {
		return nil, apiError(http.StatusBadRequest)
	}
	result, err := s.orders.result(r.Context(), "SELECT pay.list_order_feedback($1, $2)::text", id, buyer)
	if err == nil && len(result) == 0 {
		return nil, apiError(http.StatusNotFound)
	}
	return result, err
}

func (s server) submitFeedback(r *http.Request, buyer string) (json.RawMessage, error) {
	id := r.PathValue("id")
	if !orderID.MatchString(id) {
		return nil, apiError(http.StatusBadRequest)
	}
	body, err := readBody(r)
	if err != nil {
		return nil, err
	}
	var feedback struct {
		Category string `json:"category"`
		Message  string `json:"message"`
	}
	if decodeJSON(body, &feedback, "category", "message") != nil {
		return nil, apiError(http.StatusBadRequest)
	}
	switch feedback.Category {
	case "PAYMENT_STATUS", "REFUND_STATUS", "ENTITLEMENT", "OTHER":
	default:
		return nil, apiError(http.StatusBadRequest)
	}
	message := strings.Trim(feedback.Message, " \t\r\n")
	if message == "" || utf8.RuneCountInString(message) > 500 || strings.ContainsRune(message, 0) {
		return nil, apiError(http.StatusBadRequest)
	}
	result, err := s.orders.result(r.Context(), "SELECT pay.submit_order_feedback($1, $2, $3, $4)::text",
		id, buyer, feedback.Category, message)
	if err == nil && len(result) == 0 {
		return nil, apiError(http.StatusNotFound)
	}
	return result, err
}
