BEGIN;
SET LOCAL search_path = pay, pg_catalog;

ALTER TABLE orders ADD COLUMN payment_channel text NOT NULL DEFAULT 'mock'
    CHECK (payment_channel ~ '^[a-z][a-z0-9-]{0,39}$');
ALTER TABLE orders ALTER COLUMN payment_channel DROP DEFAULT;
ALTER TABLE orders DROP CONSTRAINT orders_check2;
ALTER TABLE orders ADD CONSTRAINT pending_orders_have_payment_form
    CHECK (status <> 'PENDING' OR payment_form IS NOT NULL);

DROP FUNCTION reserve_order(text, text, integer, integer);
DROP FUNCTION reconcile(uuid, integer);
DROP FUNCTION confirm_payment(uuid, integer, text);

CREATE FUNCTION reserve_order(buyer text, sku text, ttl integer, check_interval integer, selected_channel text)
RETURNS uuid LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    existing uuid;
    p products;
    requested_at bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(buyer || chr(31) || sku, 0));
    SELECT id INTO existing FROM orders WHERE user_id = buyer AND product_id = sku AND status IN ('CREATED', 'PENDING');
    IF FOUND THEN
        RETURN existing;
    END IF;
    SELECT * INTO p FROM products WHERE id = sku AND active;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    requested_at := epoch_now();
    INSERT INTO orders (user_id, product_id, product_name, amount_minor, currency, vip_days,
                        created_at, expires_at, next_check_at, payment_channel)
    VALUES (buyer, p.id, p.name, p.amount_minor, p.currency, p.vip_days,
            requested_at, requested_at + ttl, requested_at + least(ttl, check_interval), selected_channel)
    RETURNING id INTO existing;
    RETURN existing;
END
$$;

CREATE FUNCTION fulfill_virtual_purchase() RETURNS trigger LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    buyer text := NEW.payload ->> 'userId';
    sku text := NEW.payload ->> 'productId';
    received_at bigint := (NEW.payload ->> 'paidAt')::bigint;
    days integer := (NEW.payload #>> '{fulfillment,vipDays}')::integer;
BEGIN
    INSERT INTO purchases VALUES (NEW.order_id, buyer, sku, received_at);
    IF days > 0 THEN
        INSERT INTO memberships AS m VALUES (buyer, received_at + days * 86400::bigint)
        ON CONFLICT (user_id) DO UPDATE
            SET vip_until = greatest(m.vip_until, received_at) + days * 86400::bigint;
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER fulfill_on_payment_success AFTER INSERT ON outbox FOR EACH ROW
    WHEN (NEW.event_type = 'payment.succeeded') EXECUTE FUNCTION fulfill_virtual_purchase();

CREATE FUNCTION confirm_payment(merchant_order uuid, channel text, amount integer, unit text, received_at bigint)
RETURNS boolean LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
    event_id uuid;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order FOR UPDATE;
    IF NOT FOUND OR o.status NOT IN ('CREATED', 'PENDING', 'PAID')
        OR o.payment_channel IS DISTINCT FROM channel OR o.amount_minor IS DISTINCT FROM amount
        OR o.currency IS DISTINCT FROM unit OR received_at IS NULL
        OR received_at < o.created_at OR received_at >= o.expires_at THEN
        RETURN false;
    END IF;
    IF o.status = 'PAID' THEN
        RETURN o.paid_at = received_at;
    END IF;

    UPDATE orders SET status = 'PAID', paid_at = received_at WHERE id = o.id;
    INSERT INTO outbox (order_id, event_type, payload, occurred_at)
    VALUES (o.id, 'payment.succeeded', jsonb_build_object(
        'orderId', o.id, 'userId', o.user_id, 'productId', o.product_id,
        'channel', o.payment_channel, 'amountMinor', o.amount_minor, 'currency', o.currency,
        'paidAt', received_at, 'fulfillment', jsonb_build_object('vipDays', o.vip_days)
    ), epoch_now()) RETURNING id INTO event_id;
    PERFORM pg_notify('zhisui_payment_succeeded', event_id::text);
    RETURN true;
END
$$;

CREATE FUNCTION advance_check(merchant_order uuid, channel text, channel_closed boolean, check_interval integer)
RETURNS void LANGUAGE sql SET search_path = pay, pg_catalog AS $$
    UPDATE orders SET
        status = CASE WHEN channel_closed AND expires_at <= epoch_now() THEN 'CLOSED' ELSE status END,
        next_check_at = CASE WHEN expires_at <= epoch_now() THEN epoch_now() + check_interval
                             ELSE least(expires_at, epoch_now() + check_interval) END
    WHERE id = merchant_order AND payment_channel = channel AND status IN ('CREATED', 'PENDING')
$$;

CREATE FUNCTION claim_order_check(merchant_order uuid, lease_seconds integer)
RETURNS boolean LANGUAGE sql SET search_path = pay, pg_catalog AS $$
    WITH claimed AS (
        UPDATE orders SET next_check_at = epoch_now() + lease_seconds
        WHERE id = merchant_order AND status IN ('CREATED', 'PENDING') AND next_check_at <= epoch_now()
        RETURNING id
    )
    SELECT EXISTS (SELECT 1 FROM claimed)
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
    IF o.status <> 'PENDING' OR received_at >= o.expires_at THEN
        RETURN 'UNAVAILABLE';
    END IF;
    INSERT INTO mock_receipts VALUES (o.id, o.amount_minor, o.currency, received_at);
    RETURN 'RECORDED';
END
$$;

-- Serialize mock channel close checks with receipt creation at the deadline.
CREATE FUNCTION inspect_mock_order(merchant_order uuid)
RETURNS TABLE(closed boolean, amount_minor integer, currency text, paid_at bigint)
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    deadline bigint;
BEGIN
    SELECT expires_at INTO deadline FROM orders WHERE id = merchant_order AND payment_channel = 'mock' FOR UPDATE;
    RETURN QUERY SELECT r.order_id IS NULL AND coalesce(deadline <= epoch_now(), false),
        r.amount_minor, r.currency, r.paid_at
    FROM (SELECT 1) AS seed LEFT JOIN mock_receipts r ON r.order_id = merchant_order AND deadline IS NOT NULL;
END
$$;

COMMIT;
