BEGIN;
SET LOCAL search_path = pay, pg_catalog;

-- Classify the decision while holding the same row lock as simulated receipt creation.
CREATE OR REPLACE FUNCTION simulate_payment(merchant_order uuid, buyer text) RETURNS text
LANGUAGE plpgsql SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    o orders;
    received_at bigint;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order AND user_id = buyer AND payment_channel = 'mock' FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'MISSING';
    END IF;
    IF EXISTS (SELECT 1 FROM mock_receipts WHERE order_id = o.id) THEN
        RETURN 'RECORDED';
    END IF;

    IF o.status = 'CLOSED' THEN
        IF o.close_reason = 'USER_CANCELLED' THEN RETURN 'ORDER_CANCELLED'; END IF;
        RETURN 'ORDER_EXPIRED';
    END IF;
    IF o.status = 'PAID' THEN
        RETURN 'ORDER_ALREADY_PAID';
    END IF;
    IF o.cancel_requested_at IS NOT NULL THEN
        RETURN 'CANCELLATION_PENDING';
    END IF;
    received_at := epoch_now();
    IF received_at >= o.expires_at THEN
        RETURN 'PAYMENT_WINDOW_ENDED';
    END IF;
    IF o.status <> 'PENDING' THEN
        RETURN 'PAYMENT_NOT_READY';
    END IF;

    INSERT INTO mock_receipts VALUES (o.id, o.amount_minor, o.currency, received_at);
    RETURN 'RECORDED';
END
$$;

-- Keep settlement and its audit events in the existing function. Report a specific
-- mismatch only when the order facts establish it.
CREATE FUNCTION payment_evidence_outcome(merchant_order uuid, pay_channel text, provider_transaction text,
    amount integer, unit text, received_at bigint, evidence_source text)
RETURNS text LANGUAGE plpgsql SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    outcome text;
    o orders;
BEGIN
    outcome := record_payment_evidence(merchant_order, pay_channel, provider_transaction,
        amount, unit, received_at, evidence_source, NULL);
    IF outcome <> 'REJECTED' THEN
        RETURN outcome;
    END IF;

    SELECT * INTO o FROM orders WHERE id = merchant_order AND payment_channel = pay_channel;
    IF FOUND THEN
        IF amount > 0 AND o.amount_minor <> amount THEN RETURN 'PAYMENT_AMOUNT_MISMATCH'; END IF;
        IF unit ~ '^[A-Z]{3}$' AND o.currency <> unit THEN RETURN 'PAYMENT_CURRENCY_MISMATCH'; END IF;
        IF received_at >= o.expires_at AND received_at <= epoch_now() THEN RETURN 'PAYMENT_TIME_OUTSIDE_WINDOW'; END IF;
    END IF;
    RETURN 'PAYMENT_EVIDENCE_CONFLICT';
END
$$;
REVOKE EXECUTE ON FUNCTION payment_evidence_outcome(uuid, text, text, integer, text, bigint, text) FROM PUBLIC;

COMMIT;
