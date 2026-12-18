\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pay, pg_catalog;

DO $$
DECLARE
    t bigint := epoch_now();
    old_order uuid;
    cancelled uuid;
    late_order uuid;
    incorrect uuid;
    replaced uuid;
    case_id uuid;
    refund uuid;
    result text;
BEGIN
    -- Simulate verified channel evidence after the local closure, bypassing mock payment creation only in this test.
    INSERT INTO orders(user_id, product_id, product_name, amount_minor, currency, vip_days,
        status, created_at, expires_at, next_check_at, payment_channel, close_reason)
    VALUES ('closed-test-vip', 'vip-30d', 'VIP', 100, 'CNY', 30,
        'CLOSED', t - 120, t - 60, t - 50, 'mock', 'EXPIRED') RETURNING id INTO old_order;

    result := record_payment_evidence(old_order, 'mock', old_order::text, 100, 'CNY', t - 90, 'CALLBACK', NULL);
    IF result <> 'ANOMALY_RECORDED' THEN RAISE EXCEPTION 'closed receipt was discarded: %', result; END IF;
    IF record_payment_evidence(old_order, 'mock', old_order::text, 100, 'CNY', t - 90, 'QUERY', NULL) <> 'ANOMALY_KNOWN'
        OR record_payment_evidence(old_order, 'mock', old_order::text, 100, 'CNY', t - 90, 'BILL', 'mock-test-bill') <> 'ANOMALY_KNOWN'
        OR record_payment_evidence(old_order, 'other', 'other-charge', 100, 'CNY', t - 90, 'CALLBACK', NULL) <> 'REJECTED'
    THEN RAISE EXCEPTION 'receipt identity, provenance or deduplication failed'; END IF;
    SELECT id INTO STRICT case_id FROM closed_payment_cases WHERE order_id = old_order;
    IF (SELECT sources FROM closed_payment_cases WHERE id = case_id) @> ARRAY['BILL','QUERY','CALLBACK'] IS NOT TRUE
        OR (SELECT count(*) FROM outbox WHERE order_id = old_order AND event_type = 'payment.closed_order_paid') <> 1
        OR EXISTS (SELECT 1 FROM purchases WHERE order_id = old_order)
    THEN RAISE EXCEPTION 'receipt handling did not record exactly one alert and zero grants'; END IF;
    IF resolve_closed_payment(case_id, 'FULFILL', 'Verified timely payment') <> 'FULFILLED'
        OR resolve_closed_payment(case_id, 'FULFILL', 'Repeated decision') <> 'FULFILLED'
        OR resolve_closed_payment(case_id, 'REFUND', 'Conflicting decision') <> 'CONFLICT'
    THEN RAISE EXCEPTION 'fulfillment decision is not idempotent and exclusive'; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM orders o JOIN vip_grants v ON o.id = v.order_id
        WHERE o.id = old_order AND o.status = 'PAID' AND o.paid_at = t - 90
        AND v.starts_at >= t AND v.ends_at = v.starts_at + 30 * 86400
    ) OR record_payment_evidence(old_order, 'mock', old_order::text, 100, 'CNY', t - 90, 'CALLBACK', NULL) <> 'ANOMALY_KNOWN'
    THEN RAISE EXCEPTION 'compensation changed the payment time or backdated VIP'; END IF;

    result := record_payment_evidence(old_order, 'mock', old_order::text, 100, 'CNY', t - 89, 'CALLBACK', NULL);
    IF result <> 'REJECTED'
        OR NOT EXISTS (SELECT 1 FROM closed_payment_review_queue WHERE id = case_id AND review_status = 'EVIDENCE_CONFLICT')
        OR (SELECT count(*) FROM outbox WHERE order_id = old_order AND event_type = 'payment.evidence_conflict') <> 1
    THEN RAISE EXCEPTION 'conflicting replay after fulfillment was not held for review'; END IF;

    INSERT INTO orders(user_id, product_id, product_name, amount_minor, currency, vip_days, chat_uses,
        status, created_at, expires_at, next_check_at, payment_channel, close_reason, cancel_requested_at)
    VALUES ('closed-test-cancel', 'chat-reset-100', 'Card', 100, 'CNY', 0, 100,
        'CLOSED', t - 120, t - 60, t - 50, 'mock', 'USER_CANCELLED', t - 80) RETURNING id INTO cancelled;
    INSERT INTO mock_receipts VALUES (cancelled, 100, 'CNY', t - 90);
    PERFORM reconcile_mock_closed_payments();
    SELECT id INTO STRICT case_id FROM closed_payment_cases WHERE order_id = cancelled AND sources = ARRAY['BILL'];
    IF resolve_closed_payment(case_id, 'FULFILL', 'User cancelled') <> 'UNAVAILABLE'
        OR resolve_closed_payment(case_id, 'REFUND', 'Honor cancellation') <> 'REFUND_REQUESTED'
    THEN RAISE EXCEPTION 'reconciliation missed the receipt or cancellation allowed fulfillment'; END IF;
    SELECT id INTO STRICT refund FROM refunds WHERE order_id = cancelled;
    IF resolve_closed_payment(case_id, 'REFUND', 'Duplicate refund') <> 'REFUND_REQUESTED'
        OR EXISTS (SELECT 1 FROM chat_credit_grants WHERE order_id = cancelled)
    THEN RAISE EXCEPTION 'refund issued entitlements or was not idempotent'; END IF;
    PERFORM claim_refund(refund, 15);
    IF NOT finish_refund(refund, 'mock', 100, 'CNY', 'SUCCEEDED') THEN RAISE EXCEPTION 'refund confirmation failed'; END IF;
    IF resolve_closed_payment(case_id, 'REFUND', 'Already returned') <> 'REFUND_SUCCEEDED'
        OR (SELECT status FROM orders WHERE id = cancelled) <> 'CLOSED'
        OR EXISTS (SELECT 1 FROM purchases WHERE order_id = cancelled)
    THEN RAISE EXCEPTION 'closed refund changed the sales ledger'; END IF;

    INSERT INTO orders(user_id, product_id, product_name, amount_minor, currency, vip_days,
        status, created_at, expires_at, next_check_at, payment_channel, close_reason)
    VALUES ('closed-test-late', 'vip-30d', 'VIP', 100, 'CNY', 30,
        'CLOSED', t - 120, t - 60, t - 50, 'mock', 'EXPIRED') RETURNING id INTO late_order;
    PERFORM record_payment_evidence(late_order, 'mock', late_order::text, 100, 'CNY', t - 60, 'CALLBACK', NULL);
    SELECT id INTO STRICT case_id FROM closed_payment_cases WHERE order_id = late_order;
    IF resolve_closed_payment(case_id, 'FULFILL', 'At the deadline') <> 'UNAVAILABLE'
        OR resolve_closed_payment(case_id, 'REFUND', 'Outside payment window') <> 'REFUND_REQUESTED'
    THEN RAISE EXCEPTION 'deadline policy was not applied'; END IF;

    SELECT id INTO STRICT refund FROM refunds WHERE order_id = late_order;
    PERFORM claim_refund(refund, 15);
    IF NOT finish_refund(refund, 'mock', 100, 'CNY', 'FAILED')
        OR NOT finish_refund(refund, 'mock', 100, 'CNY', 'FAILED')
    THEN RAISE EXCEPTION 'failed refund result was not applied idempotently'; END IF;
    IF resolve_closed_payment(case_id, 'REFUND', 'Check failed refund') <> 'REFUND_FAILED'
        OR NOT EXISTS (SELECT 1 FROM closed_payment_review_queue WHERE id = case_id AND review_status = 'REFUND_FAILED')
        OR (SELECT count(*) FROM outbox WHERE refund_id = refund AND event_type = 'payment.closed_order_refund_failed') <> 1
    THEN RAISE EXCEPTION 'failed refund was not kept in the review queue with exactly one alert'; END IF;

    INSERT INTO orders(user_id, product_id, product_name, amount_minor, currency, vip_days,
        status, created_at, expires_at, next_check_at, payment_channel, close_reason)
    VALUES ('closed-test-mismatch', 'vip-30d', 'VIP', 100, 'CNY', 30,
        'CLOSED', t - 120, t - 60, t - 50, 'mock', 'EXPIRED') RETURNING id INTO incorrect;
    PERFORM record_payment_evidence(incorrect, 'mock', incorrect::text, 110, 'CNY', t - 90, 'BILL', 'mock-test-bill');
    SELECT id INTO STRICT case_id FROM closed_payment_cases WHERE order_id = incorrect;
    IF resolve_closed_payment(case_id, 'REFUND', 'Check discrepant amount') <> 'UNAVAILABLE'
        OR resolve_closed_payment(case_id, 'FULFILL', 'Check discrepant amount') <> 'UNAVAILABLE'
    THEN RAISE EXCEPTION 'inconsistent evidence was used for disposition'; END IF;

    INSERT INTO orders(user_id, product_id, product_name, amount_minor, currency, vip_days,
        status, created_at, expires_at, next_check_at, payment_channel, close_reason)
    VALUES ('closed-test-reordered', 'vip-30d', 'VIP', 100, 'CNY', 30,
        'CLOSED', t - 120, t - 60, t - 50, 'mock', 'EXPIRED') RETURNING id INTO replaced;
    PERFORM reserve_order('closed-test-reordered', 'vip-30d', 60, 10, 'mock');
    PERFORM record_payment_evidence(replaced, 'mock', replaced::text, 100, 'CNY', t - 90, 'QUERY', NULL);
    SELECT id INTO STRICT case_id FROM closed_payment_cases WHERE order_id = replaced;
    IF resolve_closed_payment(case_id, 'FULFILL', 'Replacement already exists') <> 'UNAVAILABLE'
    THEN RAISE EXCEPTION 'original order duplicated a replacement order'; END IF;
END
$$;
ROLLBACK;
