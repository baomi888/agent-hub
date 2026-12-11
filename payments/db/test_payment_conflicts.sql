\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pay, pg_catalog;
DO $$
DECLARE
    test_order uuid;
    created bigint;
    cutoff bigint;
BEGIN
    test_order := reserve_order('conflicts-test-user', 'practice-pack', 60, 10, 'mock');
    IF simulate_payment(test_order, 'wrong-user') <> 'MISSING'
        OR simulate_payment(test_order, 'conflicts-test-user') <> 'PAYMENT_NOT_READY' THEN
        RAISE EXCEPTION 'incorrect result for missing or unprepared order';
    END IF;
    PERFORM prepare_order(test_order, '{"method":"POST","action":"test"}');
    SELECT created_at, expires_at INTO created, cutoff FROM orders WHERE id = test_order;
    IF payment_evidence_outcome(test_order, 'mock', 'amount-test', 501, 'CNY', created, 'CALLBACK') <> 'PAYMENT_AMOUNT_MISMATCH'
        OR payment_evidence_outcome(test_order, 'mock', 'currency-test', 500, 'USD', created, 'CALLBACK') <> 'PAYMENT_CURRENCY_MISMATCH' THEN
        RAISE EXCEPTION 'incorrect amount or currency conflict';
    END IF;
    PERFORM request_order_cancellation(test_order, 'conflicts-test-user');
    IF simulate_payment(test_order, 'conflicts-test-user') <> 'CANCELLATION_PENDING' THEN
        RAISE EXCEPTION 'expected cancellation in progress';
    END IF;
    PERFORM advance_check(test_order, 'mock', true, 10, true);
    IF simulate_payment(test_order, 'conflicts-test-user') <> 'ORDER_CANCELLED' THEN
        RAISE EXCEPTION 'expected closed by user';
    END IF;

    test_order := reserve_order('conflicts-test-user', 'practice-pack', 60, 10, 'mock');
    PERFORM prepare_order(test_order, '{"method":"POST","action":"test"}');
    cutoff := epoch_now() - 1;
    UPDATE orders SET created_at = cutoff - 60, expires_at = cutoff WHERE id = test_order;
    IF simulate_payment(test_order, 'conflicts-test-user') <> 'PAYMENT_WINDOW_ENDED'
        OR payment_evidence_outcome(test_order, 'mock', 'late-test', 500, 'CNY', cutoff, 'CALLBACK') <> 'PAYMENT_TIME_OUTSIDE_WINDOW' THEN
        RAISE EXCEPTION 'incorrect conflict at payment deadline';
    END IF;
    PERFORM advance_check(test_order, 'mock', true, 10, false);
    IF simulate_payment(test_order, 'conflicts-test-user') <> 'ORDER_EXPIRED' THEN
        RAISE EXCEPTION 'expected closed by expiry';
    END IF;
END
$$;
ROLLBACK;
