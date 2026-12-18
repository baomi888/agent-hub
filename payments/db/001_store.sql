BEGIN;

CREATE SCHEMA IF NOT EXISTS pay;
SET LOCAL search_path = pay, public;

CREATE TABLE products (
    id text PRIMARY KEY,
    name text NOT NULL,
    amount_minor integer NOT NULL CHECK (amount_minor > 0),
    currency text NOT NULL CHECK (currency = 'CNY'),
    vip_days integer NOT NULL DEFAULT 0 CHECK (vip_days >= 0),
    active boolean NOT NULL DEFAULT true
);

INSERT INTO products (id, name, amount_minor, currency, vip_days) VALUES
    ('vip-30d', '知穗 VIP 月卡', 1900, 'CNY', 30),
    ('practice-pack', '练习资料包', 500, 'CNY', 0);

CREATE TABLE orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id text NOT NULL,
    product_id text NOT NULL REFERENCES products(id),
    product_name text NOT NULL,
    amount_minor integer NOT NULL CHECK (amount_minor > 0),
    currency text NOT NULL CHECK (currency = 'CNY'),
    vip_days integer NOT NULL CHECK (vip_days >= 0),
    status text NOT NULL DEFAULT 'CREATED' CHECK (status IN ('CREATED', 'PENDING', 'PAID', 'CLOSED')),
    created_at bigint NOT NULL,
    expires_at bigint NOT NULL CHECK (expires_at > created_at),
    paid_at bigint,
    next_check_at bigint NOT NULL,
    payment_form jsonb,
    CHECK ((status = 'PAID') = (paid_at IS NOT NULL)),
    CHECK (status NOT IN ('PENDING', 'PAID') OR payment_form IS NOT NULL)
);

CREATE UNIQUE INDEX one_open_order ON orders (user_id, product_id) WHERE status IN ('CREATED', 'PENDING');
CREATE INDEX orders_by_user ON orders (user_id, created_at DESC, id DESC);
CREATE INDEX orders_to_check ON orders (next_check_at, id) WHERE status IN ('CREATED', 'PENDING');

CREATE TABLE mock_receipts (
    order_id uuid PRIMARY KEY REFERENCES orders(id),
    amount_minor integer NOT NULL,
    currency text NOT NULL,
    paid_at bigint NOT NULL
);

CREATE TABLE purchases (
    order_id uuid PRIMARY KEY REFERENCES orders(id),
    user_id text NOT NULL,
    product_id text NOT NULL REFERENCES products(id),
    granted_at bigint NOT NULL
);

CREATE INDEX purchases_by_user ON purchases (user_id, granted_at DESC, order_id DESC);

CREATE TABLE memberships (
    user_id text PRIMARY KEY,
    vip_until bigint NOT NULL
);

CREATE TABLE outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL UNIQUE REFERENCES orders(id),
    event_type text NOT NULL,
    payload jsonb NOT NULL,
    occurred_at bigint NOT NULL
);

CREATE FUNCTION epoch_now() RETURNS bigint LANGUAGE sql VOLATILE
AS $$ SELECT floor(extract(epoch FROM clock_timestamp()))::bigint $$;

CREATE FUNCTION order_response(o orders) RETURNS jsonb LANGUAGE sql STABLE
AS $$
    SELECT jsonb_build_object(
        'id', o.id, 'productId', o.product_id, 'productName', o.product_name,
        'amountMinor', o.amount_minor, 'currency', o.currency, 'status', o.status,
        'createdAt', o.created_at, 'expiresAt', o.expires_at, 'paidAt', o.paid_at,
        'paymentForm', CASE WHEN o.status = 'PENDING' THEN o.payment_form END
    )
$$;

-- Both payment entry points acquire the same order lock before settling or closing.
CREATE FUNCTION confirm_payment(merchant_order uuid, amount integer, unit text) RETURNS boolean
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
    receipt mock_receipts;
    event_id uuid;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order FOR UPDATE;
    IF NOT FOUND OR o.status NOT IN ('PENDING', 'PAID')
        OR o.amount_minor IS DISTINCT FROM amount OR o.currency IS DISTINCT FROM unit THEN
        RETURN false;
    END IF;
    SELECT * INTO receipt FROM mock_receipts WHERE order_id = o.id;
    IF NOT FOUND OR receipt.amount_minor <> o.amount_minor OR receipt.currency <> o.currency
        OR receipt.paid_at >= o.expires_at THEN
        RETURN false;
    END IF;
    IF o.status = 'PAID' THEN
        RETURN true;
    END IF;

    UPDATE orders SET status = 'PAID', paid_at = receipt.paid_at WHERE id = o.id;
    INSERT INTO purchases VALUES (o.id, o.user_id, o.product_id, receipt.paid_at);
    IF o.vip_days > 0 THEN
        INSERT INTO memberships AS m VALUES (o.user_id, receipt.paid_at + o.vip_days * 86400::bigint)
        ON CONFLICT (user_id) DO UPDATE
            SET vip_until = greatest(m.vip_until, receipt.paid_at) + o.vip_days * 86400::bigint;
    END IF;
    INSERT INTO outbox (order_id, event_type, payload, occurred_at)
    VALUES (o.id, 'payment.succeeded', jsonb_build_object(
        'orderId', o.id, 'userId', o.user_id, 'productId', o.product_id,
        'amountMinor', o.amount_minor, 'currency', o.currency, 'paidAt', receipt.paid_at
    ), epoch_now()) RETURNING id INTO event_id;
    PERFORM pg_notify('zhisui_payment_succeeded', event_id::text);
    RETURN true;
END
$$;

CREATE FUNCTION reconcile(merchant_order uuid, check_interval integer) RETURNS void
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
    checked_at bigint;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order FOR UPDATE;
    IF NOT FOUND OR o.status NOT IN ('CREATED', 'PENDING') THEN
        RETURN;
    END IF;
    IF o.status = 'PENDING' AND confirm_payment(o.id, o.amount_minor, o.currency) THEN
        RETURN;
    END IF;
    checked_at := epoch_now();
    IF checked_at >= o.expires_at THEN
        UPDATE orders SET status = 'CLOSED' WHERE id = o.id;
    ELSE
        UPDATE orders SET next_check_at = least(o.expires_at, checked_at + check_interval) WHERE id = o.id;
    END IF;
END
$$;

CREATE FUNCTION reserve_order(buyer text, sku text, ttl integer, check_interval integer) RETURNS uuid
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
    p products;
    requested_at bigint;
    result uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(buyer || chr(31) || sku, 0));
    SELECT * INTO o FROM orders WHERE user_id = buyer AND product_id = sku AND status IN ('CREATED', 'PENDING');
    IF FOUND THEN
        IF o.expires_at > epoch_now() THEN
            RETURN o.id;
        END IF;
        PERFORM reconcile(o.id, check_interval);
        SELECT * INTO o FROM orders WHERE id = o.id;
        IF o.status = 'PAID' THEN
            RETURN o.id;
        END IF;
    END IF;
    SELECT * INTO p FROM products WHERE id = sku AND active;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    requested_at := epoch_now();
    INSERT INTO orders (user_id, product_id, product_name, amount_minor, currency, vip_days,
                        created_at, expires_at, next_check_at)
    VALUES (buyer, p.id, p.name, p.amount_minor, p.currency, p.vip_days,
            requested_at, requested_at + ttl, requested_at + least(ttl, check_interval))
    RETURNING id INTO result;
    RETURN result;
END
$$;

CREATE FUNCTION prepare_order(merchant_order uuid, form jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
BEGIN
    UPDATE orders SET status = 'PENDING', payment_form = form
        WHERE id = merchant_order AND status = 'CREATED' AND expires_at > epoch_now();
    SELECT * INTO o FROM orders WHERE id = merchant_order;
    RETURN order_response(o);
END
$$;

CREATE FUNCTION simulate_payment(merchant_order uuid, buyer text) RETURNS text
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    o orders;
    received_at bigint;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order AND user_id = buyer FOR UPDATE;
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

CREATE FUNCTION catalog() RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT coalesce(jsonb_agg(jsonb_build_object('id', id, 'name', name, 'amountMinor', amount_minor,
        'currency', currency, 'vipDays', vip_days) ORDER BY id), '[]'::jsonb) FROM products WHERE active
$$;

CREATE FUNCTION find_order(merchant_order uuid, buyer text) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT order_response(o) FROM orders o WHERE o.id = merchant_order AND o.user_id = buyer
$$;

CREATE FUNCTION list_orders(buyer text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT coalesce(jsonb_agg(order_response(o) ORDER BY o.created_at DESC, o.id DESC), '[]'::jsonb)
    FROM (SELECT * FROM orders WHERE user_id = buyer ORDER BY created_at DESC, id DESC LIMIT 50) o
$$;

CREATE FUNCTION entitlements(buyer text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object(
        'vipUntil', (SELECT vip_until FROM memberships WHERE user_id = buyer),
        'purchases', (SELECT coalesce(jsonb_agg(jsonb_build_object('orderId', order_id, 'productId', product_id,
            'grantedAt', granted_at) ORDER BY granted_at DESC, order_id DESC), '[]'::jsonb)
            FROM (SELECT * FROM purchases WHERE user_id = buyer ORDER BY granted_at DESC, order_id DESC LIMIT 50) p)
    )
$$;

COMMIT;
