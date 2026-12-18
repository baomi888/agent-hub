BEGIN;
SET LOCAL search_path = pay, pg_catalog;

ALTER TABLE orders ADD COLUMN cancel_requested_at bigint;
ALTER TABLE orders ADD COLUMN close_reason text CHECK (close_reason IN ('EXPIRED', 'USER_CANCELLED'));
UPDATE orders SET close_reason = 'EXPIRED' WHERE status = 'CLOSED';
ALTER TABLE orders ADD CONSTRAINT closed_orders_have_reason CHECK ((status = 'CLOSED') = (close_reason IS NOT NULL));

CREATE OR REPLACE FUNCTION order_response(o orders) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object(
        'id', o.id, 'productId', o.product_id, 'productName', o.product_name,
        'amountMinor', o.amount_minor, 'currency', o.currency, 'status', o.status,
        'createdAt', o.created_at, 'expiresAt', o.expires_at, 'paidAt', o.paid_at,
        'cancelRequestedAt', o.cancel_requested_at, 'closeReason', o.close_reason,
        'canCancelPayment', o.status IN ('CREATED', 'PENDING') AND o.cancel_requested_at IS NULL,
        'paymentForm', CASE WHEN o.status = 'PENDING' AND o.cancel_requested_at IS NULL THEN o.payment_form END,
        'refund', (SELECT refund_response(r) FROM refunds r WHERE r.order_id = o.id),
        'canRequestRefund', o.status = 'PAID' AND NOT EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.id)
            AND (o.vip_days = 0 OR (NOT EXISTS (SELECT 1 FROM vip_ledger_review WHERE user_id = o.user_id)
                AND EXISTS (SELECT 1 FROM vip_grants WHERE order_id = o.id)))
    )
$$;

CREATE FUNCTION request_order_cancellation(merchant_order uuid, buyer text) RETURNS jsonb
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
    requested bigint;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order AND user_id = buyer FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF o.status IN ('CREATED', 'PENDING') AND o.cancel_requested_at IS NULL THEN
        requested := epoch_now();
        UPDATE orders SET cancel_requested_at = requested, next_check_at = least(next_check_at, requested)
        WHERE id = o.id RETURNING * INTO o;
    END IF;
    RETURN order_response(o);
END
$$;

CREATE OR REPLACE FUNCTION prepare_order(merchant_order uuid, form jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
BEGIN
    UPDATE orders SET status = 'PENDING', payment_form = form
        WHERE id = merchant_order AND status = 'CREATED' AND expires_at > epoch_now() AND cancel_requested_at IS NULL;
    SELECT * INTO o FROM orders WHERE id = merchant_order;
    RETURN order_response(o);
END
$$;

DROP FUNCTION advance_check(uuid, text, boolean, integer);

CREATE FUNCTION advance_check(merchant_order uuid, channel text, channel_closed boolean, check_interval integer,
                              observed_cancellation boolean)
RETURNS void LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    checked_at bigint := epoch_now();
BEGIN
    IF channel_closed THEN
        UPDATE orders SET status = 'CLOSED', close_reason = CASE WHEN cancel_requested_at < expires_at
            THEN 'USER_CANCELLED' ELSE 'EXPIRED' END
        WHERE id = merchant_order AND payment_channel = channel AND status IN ('CREATED', 'PENDING')
            AND (cancel_requested_at IS NOT NULL OR expires_at <= checked_at);
    END IF;
    UPDATE orders SET next_check_at = CASE WHEN cancel_requested_at IS NOT NULL OR expires_at <= checked_at
        THEN checked_at + check_interval ELSE least(expires_at, checked_at + check_interval) END
    WHERE id = merchant_order AND payment_channel = channel AND status IN ('CREATED', 'PENDING')
        AND (cancel_requested_at IS NOT NULL) = observed_cancellation;
END
$$;

CREATE OR REPLACE FUNCTION simulate_payment(merchant_order uuid, buyer text) RETURNS text
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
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
    received_at := epoch_now();
    IF o.status <> 'PENDING' OR received_at >= o.expires_at OR o.cancel_requested_at IS NOT NULL THEN
        RETURN 'UNAVAILABLE';
    END IF;
    INSERT INTO mock_receipts VALUES (o.id, o.amount_minor, o.currency, received_at);
    RETURN 'RECORDED';
END
$$;

-- Cancel requests and mock receipts serialize on the same order row.
CREATE OR REPLACE FUNCTION inspect_mock_order(merchant_order uuid)
RETURNS TABLE(closed boolean, amount_minor integer, currency text, paid_at bigint)
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order AND payment_channel = 'mock' FOR UPDATE;
    RETURN QUERY SELECT r.order_id IS NULL AND coalesce(o.cancel_requested_at IS NOT NULL OR o.expires_at <= epoch_now(), false),
        r.amount_minor, r.currency, r.paid_at
    FROM (SELECT 1) AS seed LEFT JOIN mock_receipts r ON r.order_id = o.id;
END
$$;

COMMIT;
